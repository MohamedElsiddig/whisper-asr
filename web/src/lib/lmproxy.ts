/**
 * #56n / #56n3 / #64a–h (approved 2026-10-29/30) + #66 (approved 2026-10-31): pure helpers for the LM Studio proxy card
 * (System → Connections). Every sentence the card shows for a backend state lives here so it can be unit-tested.
 * Contract: docs/API-CONTRACT.md "LM Studio conversation proxy".
 */
import type { ProxyReason, ProxyRecent, ProxyRouteRow, ProxyState, ProxyTest } from "../api/types";

/** The card's header pill. */
export function proxyPill(s: Pick<ProxyState, "enabled" | "state" | "port">): { tone: "ok" | "bad" | "neutral"; text: string } {
  if (!s.enabled) return { tone: "neutral", text: "Off" };
  if (s.state === "listening") return { tone: "ok", text: `Listening · :${s.port}` };
  return { tone: "bad", text: "Not listening" };
}

/** 64b: the not-listening strip per `reason`, with the one way out the card offers. */
export type ReasonAction = "retry" | "wording" | "network" | "allowlist" | "create_key";
export function reasonStrip(reason: ProxyReason, o: { port: number; host: string }): { b: string; rest: string; action: ReasonAction } {
  const p = o.port;
  switch (reason) {
    case "port_in_use":
      return { b: `Not listening: port ${p} is used by another program on this machine.`, rest: " Stop that program, then try again.", action: "retry" };
    case "bind_failed":
      // S5: a bind on every address (0.0.0.0 / ::) is said in words, never as 0.0.0.0.
      return { b: `Not listening: port ${p} couldn't be opened ${isAllHost(o.host) ? "on every address" : `on ${o.host}`}.`, rest: " Check Network access above, then try again.", action: "retry" };
    case "port_is_lmstudio":
      return { b: `Not listening: ${p} is LM Studio's own port`, rest: " (the port in System → Text model). Change LM Studio's address there.", action: "wording" };
    case "port_reserved":
      return { b: `Not listening: port ${p} is inside the listener ports.`, rest: ` Pick a Network access range that leaves ${p} free.`, action: "network" };
    case "needs_allowlist":
      return { b: "Not listening:", rest: " this port is open to your network and has no allowlist.", action: "allowlist" };
    case "no_key":
      return { b: "Not listening: there is no API key yet.", rest: " Create one, then paste it into Home Assistant.", action: "create_key" };
  }
}

/** 64d: the Test result line. `kind` picks the way out next to it. */
export function testLine(
  t: ProxyTest,
  o: { port: number; fixedModel: string | null },
): { ok: boolean; title: string; text: string; strong?: string; after?: string; action?: "wording" | "model" } {
  const n = t.models.length;
  const models = `${n} model${n === 1 ? "" : "s"}`;
  if (!t.listening) {
    return {
      ok: false,
      title: "Test failed",
      text: `· the proxy isn't listening on :${o.port} (see above).${t.upstream_ok ? ` LM Studio answered with ${models}.` : t.error ? ` ${t.error}` : ""}`,
      action: t.upstream_ok ? undefined : "wording",
    };
  }
  if (!t.upstream_ok) return { ok: false, title: "Test failed", text: `· ${t.error ?? "LM Studio did not answer."}`, action: "wording" };
  if (o.fixedModel && !t.models.includes(o.fixedModel)) {
    return {
      ok: false,
      title: "Test: model missing",
      text: "· LM Studio is up, but ",
      strong: o.fixedModel,
      after: " isn't in its list any more. “Always use” sends every turn to it.",
      action: "model",
    };
  }
  return { ok: true, title: "Test passed", text: `· listening on :${o.port} · LM Studio answered with ${models} · ${t.latency_ms} ms` };
}

/** 64e: the request kind, in words (route key → label). */
const ROUTE_WORDS: Record<string, string> = {
  chat: "Conversations",
  responses: "Responses",
  messages: "Messages",
  completions: "Completions",
  models: "Model list",
  model: "Model list",
  v0_models: "Model list",
  v0_model: "Model list",
  v1_models: "Model list",
  download_status: "Download status",
  load: "Load model",
  unload: "Unload model",
  blocked: "Not passed through",
  // #66f: the routes the proxy serves as LM Studio
  native_chat: "LM Studio chat",
  v0_chat: "Chat (v0)",
  v0_completions: "Completions (v0)",
  embeddings: "Embeddings",
  v0_embeddings: "Embeddings (v0)",
  response_get: "Read response",
  response_cancel: "Stop response",
  response_delete: "Delete response",
  download: "Download model",
  native_read: "Model info",
};
export const routeLabel = (route: string) => ROUTE_WORDS[route] ?? "Other";

/** 64e: a request's result, in words (colour is never the only signal). */
export function proxyOutcome(r: Pick<ProxyRecent, "outcome" | "stream" | "status" | "duration_ms">, limits?: Pick<ProxyState["limits"], "max_concurrent" | "idle_sec" | "max_sec">): { ok: boolean; text: string } {
  const max = limits?.max_concurrent ?? 4;
  switch (r.outcome) {
    case "ok":
      return { ok: true, text: r.stream ? "Answered · streamed" : "Answered" };
    case "cancelled":
      return { ok: false, text: "Stopped by Home Assistant" };
    case "blocked":
      return { ok: false, text: "Refused · not passed through" };
    case "load_disabled":
      return { ok: false, text: "Refused · Manage models is off" }; // #66f: load, unload or download (ring route = the real key, outcome `load_disabled`)
    case "method_not_allowed":
      return { ok: false, text: "Refused · wrong method" };
    case "busy":
      return { ok: false, text: `Busy · ${max} answers already running` };
    case "upstream_error":
      return { ok: false, text: r.status ? `LM Studio answered ${r.status}` : "LM Studio answered with an error" };
    case "lmstudio_unreachable":
      return { ok: false, text: "LM Studio not answering" };
    case "lmstudio_auth":
      return { ok: false, text: "LM Studio refused the token" };
    case "lmstudio_redirect":
      return { ok: false, text: "LM Studio redirected (not followed)" };
    case "lmstudio_timeout":
      return { ok: false, text: "Timed out (no first word)" };
    case "timeout": {
      const idle = limits?.idle_sec;
      const total = limits?.max_sec;
      if (total && r.duration_ms != null && r.duration_ms >= total * 1000) return { ok: false, text: `Cut off · the answer ran over ${fmtLimit(total)}` };
      return { ok: false, text: idle ? `Cut off · LM Studio went quiet for ${idle} s` : "Cut off · LM Studio went quiet" };
    }
    case "upstream_broke":
      return { ok: false, text: "Cut off · LM Studio broke off" };
    case "write_stall":
      return { ok: false, text: "Home Assistant stopped reading" };
    case "body_timeout":
    case "body_too_large":
    case "invalid_json":
    case "unsupported_media_type":
      return { ok: false, text: "Refused · bad request" };
    case "proxy_error":
      return { ok: false, text: "Error" };
    default:
      return { ok: false, text: "Error" };
  }
}
const fmtLimit = (sec: number) => (sec % 60 === 0 ? `${sec / 60} min` : `${sec} s`);

/** #66b: a route-table status, in words (the table's column is narrow, so the switch reads "Needs switch"). */
export const ROUTE_STATUS: Record<ProxyRouteRow["status"], { cls: "fw" | "mg" | "nv"; line: string; table: string }> = {
  forwarded: { cls: "fw", line: "Forwarded", table: "Forwarded" },
  switch: { cls: "mg", line: "With Manage models", table: "Needs switch" },
  never: { cls: "nv", line: "Never", table: "Never" },
};

/**
 * Bug (7 Nov): the table's status of one route *now*. The backend's `switch` says the route depends on Manage models;
 * the row follows the saved switch (`allow_load`): Forwarded while it is on, Needs switch while it is off.
 */
export function liveRouteStatus(status: ProxyRouteRow["status"], allowLoad: boolean): ProxyRouteRow["status"] {
  return status === "switch" && allowLoad ? "forwarded" : status;
}

/** #66b: the small line next to each group's name (a group the card doesn't know has none). */
const GROUP_HINTS: Record<string, string> = {
  "Chat and text": "they load a model, so they take turns with the listeners on the GPU",
  "Stored responses": "answers LM Studio keeps",
  "Looking things up": "reads change nothing",
  "Managing models": "only while Manage models is on",
};

/**
 * #66b: `routes.table` grouped for the disclosure, in the backend's order (a group is opened by its first row, so
 * the card never reorders the surface). Rows with an unknown status are dropped; null when there is no table (an
 * older backend — the card then shows the old "Passed through" lines).
 */
export function routeGroups(table: ProxyRouteRow[] | null | undefined): { name: string; hint: string | null; rows: ProxyRouteRow[] }[] | null {
  if (!Array.isArray(table) || !table.length) return null;
  const out: { name: string; hint: string | null; rows: ProxyRouteRow[] }[] = [];
  for (const r of table) {
    if (!r || !Object.hasOwn(ROUTE_STATUS, r.status)) continue; // own keys only: "toString" is no status
    let g = out.find((x) => x.name === r.group);
    if (!g) out.push((g = { name: r.group, hint: GROUP_HINTS[r.group] ?? null, rows: [] }));
    g.rows.push(r);
  }
  return out.length ? out : null;
}

/** #66f: the address for other LM Studio / OpenAI clients — the Home Assistant URL without its `/v1`. */
export const otherAppsUrl = (url: string | null) => (url ? url.replace(/\/v1\/?$/, "") : null);

/** 56n3 / 64g: the token line next to LM Studio. */
export function tokenText(u: ProxyState["upstream"], lastAuth: ProxyTest["auth"] | undefined): string {
  if (!u.token_set) return "(not set)";
  if (!u.token_applies) return "(set · saved for another address — not sent)";
  if (lastAuth === "refused") return "(set · refused)";
  return "(set)";
}

/** 64c: `lmp_••••3f9a`. */
export const maskedKey = (hint: string | null | undefined) => `lmp_••••${hint ?? ""}`;
/** 64c: the shortened key in the Home Assistant block (`lmp_Q7dK…3f9a`). */
export const shortKey = (key: string) => (key.length > 16 ? `${key.slice(0, 8)}…${key.slice(-4)}` : key);

/** `30 Oct, 14:02` (local time). */
export function createdText(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (isNaN(d.getTime())) return null;
  const day = d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false });
  return `${day}, ${time}`;
}

const isLoopbackHost = (h: string) => !h || /^127\./.test(h) || h === "::1" || h === "localhost";
function isAllHost(h: string) {
  return h === "0.0.0.0" || h === "::";
}

/**
 * 64h: the URL Home Assistant should use, or null when only this machine can reach the proxy ("Turn on Network
 * access first"). A bind on every address is replaced by the address Home Assistant should use (`hostForHa`).
 */
export function haUrl(s: Pick<ProxyState, "url_hint" | "bind" | "port" | "published">, hostForHa: string | null): string | null {
  if (!s.published || isLoopbackHost(s.bind)) return null;
  if (isAllHost(s.bind)) return hostForHa ? `http://${hostForHa.includes(":") ? `[${hostForHa}]` : hostForHa}:${s.port}/v1` : null;
  return s.url_hint;
}

/** 64g: the network is off for the proxy (loopback bind or the port not published). */
export const proxyLocalOnly = (s: Pick<ProxyState, "bind" | "published" | "warnings">) => !s.published || isLoopbackHost(s.bind) || s.warnings.includes("not_published");

/** 64f: the refused-callers counts; null when there is nothing to say. */
export function refusedCounts(c: ProxyState["counters"]): { unauthorized: number; denied: number; busy: number } | null {
  if (!c.unauthorized && !c.denied && !c.busy) return null;
  return { unauthorized: c.unauthorized, denied: c.denied, busy: c.busy };
}

/** 64h: a 422 from PATCH, in words; `field` says where it goes. */
export function patchError(code: string | null, field: string | null, fallback: string): { field: "model" | "allow" | null; text: string } {
  switch (code) {
    case "model_required":
      return { field: "model", text: "Pick the model to always use." };
    case "bad_model":
      return { field: "model", text: "That model name can't be used: letters, digits and . _ : @ / - only." };
    case "bad_allow":
      return { field: "allow", text: "Use IP addresses or ranges (CIDR), at most 32." };
    default:
      return { field: field === "model" ? "model" : field === "allow" ? "allow" : null, text: fallback };
  }
}
