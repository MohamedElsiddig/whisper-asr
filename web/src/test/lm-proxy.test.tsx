/**
 * #56n / #56n3 / #64a–h + #66 — the LM Studio proxy card (System → Connections) and lib/lmproxy.
 * Every request is a fake: no backend, no LM Studio, no provider, no paid call. [sample] data only
 * (laptop 192.168.1.50, Home Assistant 192.168.1.60, an unknown device 192.168.1.77).
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ProxyRecent, ProxyRouteRow, ProxyState, ProxyTest } from "../api/types";
import { CHANGE_DEBOUNCE_MS } from "../api/changes";
import { emitChange } from "./changeFeed";
import { LmProxyCard } from "../components/LmProxy";
import {
  createdText,
  haUrl,
  liveRouteStatus,
  maskedKey,
  otherAppsUrl,
  patchError,
  proxyOutcome,
  proxyPill,
  reasonStrip,
  routeGroups,
  routeLabel,
  shortKey,
  testLine,
  tokenText,
} from "../lib/lmproxy";

const KEY = "lmp_Q7dK2xV9pLm4Rt8Nc1Wz5Hs0Jy3Ab6UeFgTi4Ro3f9a"; // [sample]
const LIMITS = { max_concurrent: 4, max_body_mb: 8, first_byte_sec: 120, idle_sec: 60, max_sec: 600, write_stall_sec: 30, body_sec: 30 };

const state = (o: Partial<ProxyState> = {}): ProxyState => ({
  enabled: true,
  state: "listening",
  reason: null,
  port: 10320,
  bind: "192.168.1.50",
  published: true,
  url_hint: "http://192.168.1.50:10320/v1",
  upstream: { base_url: "host.docker.internal:1234", token_set: true, token_applies: true },
  allow_mcp: false,
  allow_load: false,
  model_mode: "passthrough",
  model: null,
  allow: ["192.168.1.60"],
  allow_any: false,
  key: { set: true, hint: "3f9a", created_at: "2026-10-30T14:02:00" },
  routes: { always: [], switch_load: [], blocked: [] },
  limits: LIMITS,
  counters: { requests: 0, denied: 0, unauthorized: 0, blocked: 0, busy: 0, mcp_removed: 0, upstream_errors: 0 },
  warnings: [],
  recent: [],
  ...o,
});
const rq = (o: Partial<ProxyRecent> = {}): ProxyRecent => ({
  at: "2026-10-30T14:02:12", peer: "192.168.1.60", route: "chat", method: "POST", model: "qwen3.8-4b", model_from: "request", stream: true,
  status: 200, outcome: "ok", first_byte_ms: 310, duration_ms: 1100, bytes_in: 900, bytes_out: 4000, mcp_removed: 0, ...o,
});
const okTest = (o: Partial<ProxyTest> = {}): ProxyTest => ({ listening: true, upstream_ok: true, models: ["qwen3.8-4b", "nvidia-nemotron-3.5-bolt-e4b"], auth: null, latency_ms: 84, error: null, ...o });

type Handler = (body: any) => Response | Promise<Response>;
const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
let calls: { method: string; url: string; body: any }[] = [];
function mockApi(routes: Record<string, Handler>) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ method, url, body });
      const h = routes[`${method} ${url}`];
      if (!h) return json({ error: "not found", detail: "not found" }, 404);
      return h(body);
    }),
  );
}
const writes = () => calls.filter((c) => c.method !== "GET");
const card = () => screen.getByRole("region", { name: "LM Studio proxy" });

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("lib/lmproxy", () => {
  it("64b: every not-listening reason has words and one way out", () => {
    const o = { port: 10320, host: "192.168.1.50" };
    expect(reasonStrip("port_in_use", o)).toMatchObject({ b: "Not listening: port 10320 is used by another program on this machine.", action: "retry" });
    expect(reasonStrip("bind_failed", o)).toMatchObject({ b: "Not listening: port 10320 couldn't be opened on 192.168.1.50.", action: "retry" });
    expect(reasonStrip("port_is_lmstudio", o)).toMatchObject({ b: "Not listening: 10320 is LM Studio's own port", action: "wording" });
    expect(reasonStrip("port_reserved", o)).toMatchObject({ b: "Not listening: port 10320 is inside the listener ports.", action: "network" });
    expect(reasonStrip("needs_allowlist", o)).toMatchObject({ rest: " this port is open to your network and has no allowlist.", action: "allowlist" });
    expect(reasonStrip("no_key", o)).toMatchObject({ b: "Not listening: there is no API key yet.", action: "create_key" });
  });

  it("64d: the Test result variants", () => {
    const o = { port: 10320, fixedModel: null };
    expect(testLine(okTest(), o)).toMatchObject({ ok: true, title: "Test passed", text: "· listening on :10320 · LM Studio answered with 2 models · 84 ms" });
    const down = "LM Studio at host.docker.internal:1234 is not answering — is it running and serving on the network?";
    expect(testLine(okTest({ upstream_ok: false, models: [], error: down }), o)).toMatchObject({ ok: false, title: "Test failed", text: `· ${down}`, action: "wording" });
    expect(testLine(okTest({ upstream_ok: false, models: [], auth: "refused", error: "LM Studio refused the token — check it." }), o).action).toBe("wording");
    expect(testLine(okTest({ upstream_ok: false, models: [], auth: "required", error: "LM Studio needs a token." }), o).text).toBe("· LM Studio needs a token.");
    expect(testLine(okTest({ models: ["other"] }), { port: 10320, fixedModel: "qwen3.8-4b" })).toMatchObject({ title: "Test: model missing", strong: "qwen3.8-4b", action: "model" });
    expect(testLine(okTest({ listening: false, models: Array(6).fill("m") }), o)).toMatchObject({ ok: false, text: "· the proxy isn't listening on :10320 (see above). LM Studio answered with 6 models." });
  });

  it("64e: every route and outcome has words", () => {
    expect(["chat", "responses", "messages", "completions", "models", "v1_models", "load", "unload", "blocked", "x"].map(routeLabel)).toEqual([
      "Conversations", "Responses", "Messages", "Completions", "Model list", "Model list", "Load model", "Unload model", "Not passed through", "Other",
    ]);
    const words = (outcome: string, x: Partial<ProxyRecent> = {}) => proxyOutcome(rq({ outcome, ...x }), LIMITS);
    expect(words("ok")).toEqual({ ok: true, text: "Answered · streamed" });
    expect(words("ok", { stream: false }).text).toBe("Answered");
    expect(words("cancelled").text).toBe("Stopped by Home Assistant");
    expect(words("blocked").text).toBe("Refused · not passed through");
    expect(words("load_disabled").text).toBe("Refused · Manage models is off");
    expect(words("method_not_allowed").text).toBe("Refused · wrong method");
    expect(words("busy").text).toBe("Busy · 4 answers already running");
    expect(words("upstream_error", { status: 500 }).text).toBe("LM Studio answered 500");
    expect(words("lmstudio_unreachable").text).toBe("LM Studio not answering");
    expect(words("lmstudio_auth").text).toBe("LM Studio refused the token");
    expect(words("lmstudio_timeout").text).toBe("Timed out (no first word)");
    expect(words("timeout", { duration_ms: 60200 }).text).toBe("Cut off · LM Studio went quiet for 60 s");
    expect(words("timeout", { duration_ms: 600_000 }).text).toBe("Cut off · the answer ran over 10 min");
    expect(words("upstream_broke").text).toBe("Cut off · LM Studio broke off");
    expect(words("write_stall").text).toBe("Home Assistant stopped reading");
    for (const c of ["body_timeout", "body_too_large", "invalid_json", "unsupported_media_type"]) expect(words(c).text).toBe("Refused · bad request");
    expect(words("proxy_error")).toEqual({ ok: false, text: "Error" });
  });

  it("64c / 64g / 64h: key, token, URL and 422 words", () => {
    expect(maskedKey("3f9a")).toBe("lmp_••••3f9a");
    expect(shortKey(KEY)).toBe("lmp_Q7dK…3f9a");
    expect(createdText("2026-10-30T14:02:00")).toBe("30 Oct, 14:02");
    expect(tokenText({ base_url: "h:1", token_set: false, token_applies: false }, null)).toBe("(not set)");
    expect(tokenText({ base_url: "h:1", token_set: true, token_applies: false }, null)).toBe("(set · saved for another address — not sent)");
    expect(tokenText({ base_url: "h:1", token_set: true, token_applies: true }, "refused")).toBe("(set · refused)");
    expect(haUrl(state(), null)).toBe("http://192.168.1.50:10320/v1");
    expect(haUrl(state({ bind: "127.0.0.1" }), null)).toBeNull();
    expect(haUrl(state({ published: false }), null)).toBeNull();
    expect(haUrl(state({ bind: "0.0.0.0" }), "192.168.1.50")).toBe("http://192.168.1.50:10320/v1");
    expect(patchError("model_required", "model", "pick the model to always use")).toEqual({ field: "model", text: "Pick the model to always use." });
    expect(proxyPill(state({ state: "error" }))).toEqual({ tone: "bad", text: "Not listening" });
    expect(proxyPill(state())).toEqual({ tone: "ok", text: "Listening · :10320" });
  });
});

describe("LM Studio proxy card", () => {
  it("off: one switch and the hint; switching on makes the key, shows it once (lmp_), then only masked", async () => {
    let s = state({ enabled: false, state: "off", key: { set: false, hint: null, created_at: null } });
    mockApi({
      "GET /api/lm-proxy": () => json(s),
      "PATCH /api/lm-proxy": (b) => {
        s = state({ ...b, key: { set: true, hint: "3f9a", created_at: "2026-10-30T14:02:00" } });
        return json({ ...s, key: KEY });
      },
    });
    const { unmount } = render(<LmProxyCard />);
    expect(await screen.findByText(/Off: Home Assistant calls LM Studio directly/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Test" })).toBeNull();
    fireEvent.click(screen.getByRole("checkbox", { name: "LM Studio proxy on" }));
    expect(await screen.findByText(KEY)).toBeInTheDocument();
    expect(writes()).toEqual([{ method: "PATCH", url: "/api/lm-proxy", body: { enabled: true } }]);
    expect(screen.getByText(/Shown once — copy it into Home Assistant now/)).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Copy API key" })).toHaveLength(2);
    expect(screen.getByText("lmp_Q7dK…3f9a")).toBeInTheDocument();
    // 64a: the port is fixed — no Edit next to it
    expect(screen.getByText("fixed · outside the listener ports, never LM Studio's own")).toBeInTheDocument();
    // never persisted
    expect(JSON.stringify({ ...localStorage })).not.toContain("lmp_");
    expect(JSON.stringify({ ...sessionStorage })).not.toContain("lmp_");
    unmount();
    render(<LmProxyCard />);
    expect(await screen.findByText("lmp_••••3f9a")).toBeInTheDocument();
    expect(screen.queryByText(KEY)).toBeNull();
    expect(screen.getByText("created 30 Oct, 14:02")).toBeInTheDocument();
    expect(screen.getByText("the key you saved (ends 3f9a)")).toBeInTheDocument();
  });

  it("64c: Rotate key asks first; Cancel writes nothing; Make a new key shows the new key once", async () => {
    mockApi({
      "GET /api/lm-proxy": () => json(state()),
      "POST /api/lm-proxy/key": () => json({ key: KEY, key_hint: "3f9a", created_at: "2026-10-30T15:00:00" }),
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Rotate key" }));
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent("The old key stops working at once");
    fireEvent.click(within(dlg).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(writes()).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Rotate key" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Make a new key" }));
    expect(await screen.findByText(KEY)).toBeInTheDocument();
    expect(writes()).toEqual([{ method: "POST", url: "/api/lm-proxy/key", body: undefined }]);
  });

  it("64d: Test → passed line; LM Studio down → the API sentence + Open Text model; model missing → Pick a model", async () => {
    let t = okTest();
    mockApi({ "GET /api/lm-proxy": () => json(state({ model_mode: "fixed", model: "qwen3.8-4b" })), "POST /api/lm-proxy/test": () => json(t) });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    expect(await screen.findByText("Test passed")).toBeInTheDocument();
    expect(screen.getByText(/LM Studio answered with 2 models · 84 ms/)).toBeInTheDocument();
    t = okTest({ upstream_ok: false, models: [], error: "LM Studio at host.docker.internal:1234 is not answering — is it running and serving on the network?" });
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect(await screen.findByText(/is not answering — is it running/)).toBeInTheDocument();
    const line = screen.getByText("Test failed").closest("p")!;
    expect(within(line).getByRole("link", { name: "Open Text model" })).toHaveAttribute("href", "#/system?tab=text");
    t = okTest({ models: ["nvidia-nemotron-3.5-bolt-e4b"] });
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect(await screen.findByText("Test: model missing")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pick a model" }));
    expect(screen.getByRole("combobox", { name: "LM Studio model" })).toHaveFocus();
  });

  it("64h: Always use without a model → the 422 in words; picking one saves it; the list comes from Test", async () => {
    let s = state();
    mockApi({
      "GET /api/lm-proxy": () => json(s),
      "POST /api/lm-proxy/test": () => json(okTest()),
      "PATCH /api/lm-proxy": (b) => {
        if (b.model_mode === "fixed" && !b.model && !s.model) return json({ error: "pick the model to always use", detail: "pick the model to always use", code: "model_required", field: "model" }, 422);
        s = state({ ...s, ...b });
        return json(s);
      },
    });
    render(<LmProxyCard />);
    const sel = await screen.findByRole("combobox", { name: "LM Studio model" });
    expect(sel).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: "Always use:" }));
    expect(await screen.findByText("Pick the model to always use.")).toBeInTheDocument();
    expect(sel).toBeEnabled();
    expect(sel).toHaveAttribute("aria-invalid", "true");
    await waitFor(() => expect(within(sel).getAllByRole("option").map((o) => o.textContent)).toEqual(["Pick a model…", "qwen3.8-4b", "nvidia-nemotron-3.5-bolt-e4b"]));
    fireEvent.change(sel, { target: { value: "qwen3.8-4b" } });
    await waitFor(() => expect(writes().at(-1)).toEqual({ method: "PATCH", url: "/api/lm-proxy", body: { model_mode: "fixed", model: "qwen3.8-4b" } }));
    await waitFor(() => expect(screen.queryByText("Pick the model to always use.")).toBeNull());
    expect(screen.getByText(/The list is LM Studio's own \(refreshed by Test\)/)).toBeInTheDocument();
  });

  it("64b: needs_allowlist offers Home Assistant's address; port_in_use → Try again re-applies; no_key → Create key", async () => {
    let s = state({ state: "error", reason: "needs_allowlist", allow: [] });
    mockApi({
      "GET /api/lm-proxy": () => json(s),
      "PATCH /api/lm-proxy": (b) => {
        s = state({ ...s, ...b, state: "listening", reason: null });
        return json(s);
      },
    });
    const { unmount } = render(<LmProxyCard haAddrs={["192.168.1.60"]} />);
    expect(await screen.findByText("Not listening")).toBeInTheDocument();
    expect(screen.getByText(/has no allowlist/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add 192.168.1.60" }));
    await waitFor(() => expect(writes()).toEqual([{ method: "PATCH", url: "/api/lm-proxy", body: { allow: ["192.168.1.60"] } }]));
    expect(await screen.findByText("Listening · :10320")).toBeInTheDocument();
    unmount();

    s = state({ state: "error", reason: "port_in_use" });
    render(<LmProxyCard />);
    expect(await screen.findByText(/port 10320 is used by another program/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(writes()).toContainEqual({ method: "PATCH", url: "/api/lm-proxy", body: {} }));
  });

  it("64b: no_key → Create key posts /key then re-applies", async () => {
    mockApi({
      "GET /api/lm-proxy": () => json(state({ state: "error", reason: "no_key", key: { set: false, hint: null, created_at: null } })),
      "POST /api/lm-proxy/key": () => json({ key: KEY, key_hint: "3f9a", created_at: "2026-10-30T15:00:00" }),
      "PATCH /api/lm-proxy": () => json(state()),
    });
    render(<LmProxyCard />);
    expect(await screen.findByText("Not listening: there is no API key yet.")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Create key" })[0]);
    expect(await screen.findByText(KEY)).toBeInTheDocument();
    expect(writes().map((w) => `${w.method} ${w.url}`)).toEqual(["POST /api/lm-proxy/key", "PATCH /api/lm-proxy"]);
  });

  it("64b: port_reserved → Change… opens Network access; port_is_lmstudio → Open Text model", async () => {
    const onNetwork = vi.fn();
    mockApi({ "GET /api/lm-proxy": () => json(state({ state: "error", reason: "port_reserved" })) });
    const { unmount } = render(<LmProxyCard onNetwork={onNetwork} />);
    fireEvent.click(await screen.findByRole("button", { name: "Change…" }));
    expect(onNetwork).toHaveBeenCalledOnce();
    unmount();
    mockApi({ "GET /api/lm-proxy": () => json(state({ state: "error", reason: "port_is_lmstudio" })) });
    render(<LmProxyCard />);
    const strip = (await screen.findByText(/is LM Studio's own port/)).closest(".ha-why")!;
    expect(within(strip as HTMLElement).getByRole("link", { name: "Open Text model" })).toBeInTheDocument();
  });

  it("64e + 64f: Recent requests in words with no request text; refused callers as counts", async () => {
    mockApi({
      "GET /api/lm-proxy": () =>
        json(state({
          counters: { requests: 9, denied: 2, unauthorized: 3, blocked: 0, busy: 1, mcp_removed: 1, upstream_errors: 0 },
          recent: [rq(), rq({ at: "2026-10-30T14:01:42", mcp_removed: 1 }), rq({ route: "models", method: "GET", model: null, stream: false, first_byte_ms: 12, duration_ms: 14 }), rq({ outcome: "busy", status: 429, first_byte_ms: null, duration_ms: 2 }), rq({ route: "load", outcome: "load_disabled", model: null, first_byte_ms: null, duration_ms: 1 }), rq({ model_from: "fixed" })],
        })),
    });
    render(<LmProxyCard />);
    const table = await screen.findByRole("table");
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Time", "From", "Request", "Model", "First word", "Total", "Result"]);
    expect(within(table).getAllByText("Answered · streamed").length).toBe(3);
    expect(within(table).getByText("MCP tool removed")).toBeInTheDocument();
    expect(within(table).getByText("Model list")).toBeInTheDocument();
    expect(within(table).getByText("Busy · 4 answers already running")).toBeInTheDocument();
    expect(within(table).getByText("Refused · Manage models is off")).toBeInTheDocument();
    expect(within(table).getByText("always use")).toBeInTheDocument();
    expect(within(table).getAllByText("310 ms").length).toBeGreaterThan(0);
    expect(screen.getByText("Last 20, memory only. What was said is never kept or logged.")).toBeInTheDocument();
    expect(screen.getByText("3 refused")).toBeInTheDocument();
    expect(screen.getByText("2 blocked")).toBeInTheDocument();
    expect(screen.getByText("1 turned away")).toBeInTheDocument();
    expect(screen.getByText(/since the app started/)).toBeInTheDocument();
    expect(screen.queryByText(/last from/)).toBeNull();
  });

  it("64g: Wording on another source, credentials in the URL, token for another address, network off", async () => {
    mockApi({
      "GET /api/lm-proxy": () =>
        json(state({
          bind: "127.0.0.1", url_hint: "http://127.0.0.1:10320/v1",
          upstream: { base_url: "host.docker.internal:1234", token_set: true, token_applies: false },
          warnings: ["upstream_not_lmstudio", "upstream_has_credentials", "token_not_for_this_host"],
        })),
    });
    const onNetwork = vi.fn();
    render(<LmProxyCard onNetwork={onNetwork} />);
    expect(await screen.findByText("The Text model uses another source now.")).toBeInTheDocument();
    expect(screen.getByText("The LM Studio address in the Text model has a user name and password in it.")).toBeInTheDocument();
    expect(screen.getByText("(set · saved for another address — not sent)")).toBeInTheDocument();
    expect(screen.getByText("Only this machine can reach port 10320.")).toBeInTheDocument();
    expect(screen.getByText(/Turn on Network access first/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Copy URL" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Let Home Assistant reach this machine…" }));
    expect(onNetwork).toHaveBeenCalledOnce();
    // 64h: LM Studio as host:port, never a URL with credentials
    expect(screen.getByText("host.docker.internal:1234")).toBeInTheDocument();
  });

  it("the switches PATCH one field each; MCP and Load stay off by default", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state()), "PATCH /api/lm-proxy": (b) => json(state(b)) });
    render(<LmProxyCard />);
    const load = await screen.findByRole("checkbox", { name: "Manage models" });
    const mcp = screen.getByRole("checkbox", { name: "MCP servers" });
    expect(load).not.toBeChecked();
    expect(mcp).not.toBeChecked();
    fireEvent.click(mcp);
    await waitFor(() => expect(writes()).toEqual([{ method: "PATCH", url: "/api/lm-proxy", body: { allow_mcp: true } }]));
    fireEvent.click(load);
    await waitFor(() => expect(writes().at(-1)?.body).toEqual({ allow_load: true }));
    expect(card()).toHaveTextContent("OpenAI Compatible 'Conversations' API");
    expect(card()).toHaveTextContent("Download, delete and settings are never passed through");
  });

  it("the allowlist: Edit, add an address, Save; a bad address is refused in words", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state()), "PATCH /api/lm-proxy": (b) => json(state(b)) });
    render(<LmProxyCard haAddrs={["192.168.1.60"]} />);
    expect(await screen.findByText("Home Assistant only")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const box = screen.getByRole("textbox", { name: "Add an address" });
    fireEvent.change(box, { target: { value: "not an ip" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Use an IP address or a range (CIDR)");
    fireEvent.change(box, { target: { value: "192.168.1.0/24" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes()).toEqual([{ method: "PATCH", url: "/api/lm-proxy", body: { allow: ["192.168.1.60", "192.168.1.0/24"], allow_any: false } }]));
  });

  it("#69: an lm_proxy change reads it while the tab is open; a closed tab waits and reads once on open", async () => {
    vi.useFakeTimers();
    try {
      mockApi({ "GET /api/lm-proxy": () => json(state()) });
      const { rerender } = render(<LmProxyCard active />);
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      const n0 = calls.length;
      await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
      expect(calls.length).toBe(n0); // no timer poll
      emitChange("lm_proxy");
      await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
      expect(calls.length).toBe(n0 + 1);
      rerender(<LmProxyCard active={false} />);
      emitChange("lm_proxy");
      await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
      expect(calls.length).toBe(n0 + 1);
      rerender(<LmProxyCard active />);
      await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
      expect(calls.length).toBeGreaterThanOrEqual(n0 + 2);
    } finally {
      vi.useRealTimers();
    }
  });
});

// #66b: GET /api/lm-proxy `routes.table` as the backend sends it (approved choices 66d = A, 66e = A): 9 / 3 / 2 / 3 / 2.
const T = (group: string, key: string | null, what: string, method: string, path: string, status: ProxyRouteRow["status"]): ProxyRouteRow => ({ group, key, what, method, path, status });
const C = "Chat and text";
const TABLE: ProxyRouteRow[] = [
  T(C, "chat", "Conversations", "POST", "/v1/chat/completions", "forwarded"),
  T(C, "completions", "Completions", "POST", "/v1/completions", "forwarded"),
  T(C, "responses", "Responses", "POST", "/v1/responses", "forwarded"),
  T(C, "messages", "Messages (Anthropic)", "POST", "/v1/messages", "forwarded"),
  T(C, "native_chat", "LM Studio chat", "POST", "/api/v1/chat", "forwarded"),
  T(C, "v0_chat", "Chat, older API (v0)", "POST", "/api/v0/chat/completions", "forwarded"),
  T(C, "v0_completions", "Completions, older API (v0)", "POST", "/api/v0/completions", "forwarded"),
  T(C, "embeddings", "Embeddings", "POST", "/v1/embeddings", "forwarded"),
  T(C, "v0_embeddings", "Embeddings, older API (v0)", "POST", "/api/v0/embeddings", "forwarded"),
  T("Stored responses", "response_get", "Read a stored response", "GET", "/v1/responses/{id}", "forwarded"),
  T("Stored responses", "response_cancel", "Stop a running response", "POST", "/v1/responses/{id}/cancel", "forwarded"),
  T("Stored responses", "response_delete", "Delete a stored response", "DELETE", "/v1/responses/{id}", "never"),
  T("Looking things up", "models", "Model list", "GET", "/v1/models · /v1/models/{id}", "forwarded"),
  T("Looking things up", "native_read", "Anything LM Studio lets you look at", "GET", "/api/v0/… · /api/v1/…", "forwarded"),
  T("Managing models", "load", "Load a model", "POST", "/api/v1/models/load", "switch"),
  T("Managing models", "unload", "Unload a model", "POST", "/api/v1/models/unload", "switch"),
  T("Managing models", "download", "Download a model", "POST", "/api/v1/models/download", "switch"),
  T("Never", null, "Any delete", "DELETE", "every route", "never"),
  T("Never", null, "LM Studio settings and any other change", "OTHER", "any write not listed above", "never"),
];
const withTable = (o: Partial<ProxyState> = {}, table: ProxyRouteRow[] = TABLE) => state({ routes: { always: [], switch_load: [], blocked: [], table }, ...o });
const NEW_KEYS: [string, string][] = [
  ["native_chat", "LM Studio chat"], ["v0_chat", "Chat (v0)"], ["v0_completions", "Completions (v0)"], ["embeddings", "Embeddings"],
  ["v0_embeddings", "Embeddings (v0)"], ["response_get", "Read response"], ["response_cancel", "Stop response"],
  ["response_delete", "Delete response"], ["download", "Download model"], ["native_read", "Model info"],
];

describe("#66 lib: the proxy serves as LM Studio", () => {
  it("66f: every new route key has its name (none falls back to Other)", () => {
    for (const [k, w] of NEW_KEYS) expect(routeLabel(k)).toBe(w);
    expect(routeLabel("no_such_route")).toBe("Other");
  });

  it("66b: routeGroups keeps the backend's groups and order, and is null for an older backend", () => {
    const g = routeGroups(TABLE)!;
    expect(g.map((x) => [x.name, x.rows.length])).toEqual([["Chat and text", 9], ["Stored responses", 3], ["Looking things up", 2], ["Managing models", 3], ["Never", 2]]);
    expect(g[0].hint).toMatch(/take turns with the listeners on the GPU/);
    expect(g.at(-1)!.hint).toBeNull();
    expect(routeGroups(undefined)).toBeNull();
    expect(routeGroups([])).toBeNull();
    // a status the card doesn't know is dropped, never drawn as "Forwarded"
    expect(routeGroups([T("X", "x", "Odd", "GET", "/x", "maybe" as ProxyRouteRow["status"])])).toBeNull();
    // an inherited key is no status either (review S1)
    expect(routeGroups([T("X", "x", "Odd", "GET", "/x", "toString" as ProxyRouteRow["status"])])).toBeNull();
    expect(routeGroups([T("X", "x", "Odd", "GET", "/x", "toString" as ProxyRouteRow["status"]), TABLE[0]])!.flatMap((g) => g.rows)).toEqual([TABLE[0]]);
  });

  it("66f: the Other apps address is the Home Assistant URL without /v1", () => {
    expect(otherAppsUrl("http://192.168.1.50:10320/v1")).toBe("http://192.168.1.50:10320");
    expect(otherAppsUrl("http://192.168.1.50:10320/v1/")).toBe("http://192.168.1.50:10320");
    expect(otherAppsUrl(null)).toBeNull();
  });
});

describe("#66 card: the proxy serves as LM Studio", () => {
  it("66a + 66c: header, note, switch names and the Manage models copy", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(withTable()) });
    render(<LmProxyCard />);
    expect(await screen.findByRole("heading", { name: "LM Studio proxy" })).toBeInTheDocument();
    expect(screen.getByText("serves as LM Studio for Home Assistant and other apps")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "LM Studio proxy on" })).toBeChecked();
    const load = screen.getByRole("checkbox", { name: "Manage models" });
    expect(load).toHaveAccessibleDescription("Off: these are refused. A download uses disk space on LM Studio's machine. Nothing is unloaded mid-answer.");
    expect(card()).toHaveTextContent("Let callers load, unload and download models");
    expect(card()).not.toHaveTextContent(/Conversation proxy|Load and unload/);
  });

  it("66b: the Serves row says forwarded / with Manage models / never, as icon + word", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(withTable()) });
    const { container } = render(<LmProxyCard />);
    await screen.findByText("Serves");
    expect(screen.queryByText("Passed through")).toBeNull();
    const lines = [...container.querySelectorAll(".lmp-ln")];
    expect(lines.map((l) => l.querySelector(".lmp-st")!.textContent)).toEqual(["Forwarded", "With Manage models", "Never"]);
    for (const l of lines) expect(l.querySelector(".lmp-st svg")).not.toBeNull();
    expect(lines[0]).toHaveTextContent("Everything LM Studio answers — OpenAI-compatible (/v1/…), Anthropic Messages and LM Studio's own API (/api/v1/chat, /api/v0/…), including any read.");
    expect(lines[1]).toHaveTextContent("Loading, unloading and downloading models — only while Manage models is on.");
    expect(lines[2]).toHaveTextContent("Deleting anything, stored responses too, and changing LM Studio's settings.");
    // the review-only "new" marker is never built, and no element uses the global `.sw` toggle class
    expect(container.querySelector("#ha-proxy .new, #ha-proxy .sw")).toBeNull();
  });

  it("66b: the route table comes from routes.table (count, groups, rows, status words)", async () => {
    const table = [...TABLE.slice(0, 17), T("Managing models", "sample", "[sample] A route only the API knows", "POST", "/api/v1/sample", "switch"), ...TABLE.slice(17)];
    mockApi({ "GET /api/lm-proxy": () => json(withTable({}, table)) });
    render(<LmProxyCard />);
    const summary = await screen.findByText("Show every route (20)");
    fireEvent.click(summary);
    const rt = screen.getByRole("table", { name: "What the proxy forwards to LM Studio" });
    expect(within(rt).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["What", "Route", "Passed to LM Studio"]);
    const groups = within(rt).getAllByRole("rowheader").map((h) => h.firstChild!.textContent);
    expect(groups).toEqual(["Chat and text", "Stored responses", "Looking things up", "Managing models", "Never"]);
    const row = within(rt).getByText("[sample] A route only the API knows").closest("tr")!;
    expect(row).toHaveTextContent("POST/api/v1/sample");
    expect(within(row).getByText("Needs switch")).toBeInTheDocument();
    const del = within(rt).getByText("Delete a stored response").closest("tr")!;
    expect(within(del).getByText("Never")).toBeInTheDocument();
    expect(within(rt).getAllByText("Forwarded")).toHaveLength(13);
    expect(within(rt).getByText("/api/v1/chat")).toBeInTheDocument();
    expect(screen.getByText("The caller's key is never sent to LM Studio and the query string is dropped.")).toBeInTheDocument();
  });

  it("bug 7 Nov: the Load / Unload / Download rows follow Manage models (Needs switch ↔ Forwarded)", async () => {
    let saved = withTable({ allow_load: false });
    mockApi({
      "GET /api/lm-proxy": () => json(saved),
      "PATCH /api/lm-proxy": (b) => json((saved = withTable({ ...saved, ...b }))),
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByText("Show every route (19)"));
    const rt = screen.getByRole("table", { name: "What the proxy forwards to LM Studio" });
    const managed = () =>
      ["Load a model", "Unload a model", "Download a model"].map((w) => within(rt).getByText(w).closest("tr")!.querySelector("td.s")!.textContent);
    expect(managed()).toEqual(["Needs switch", "Needs switch", "Needs switch"]);

    const load = screen.getByRole("checkbox", { name: "Manage models" });
    fireEvent.click(load);
    await waitFor(() => expect(writes().at(-1)?.body).toEqual({ allow_load: true }));
    await waitFor(() => expect(load).toBeChecked());
    expect(managed()).toEqual(["Forwarded", "Forwarded", "Forwarded"]);
    expect(within(rt).getByText("Load a model").closest("tr")!.querySelector(".lmp-st")).toHaveClass("fw");
    expect(within(rt).queryByText("Needs switch")).toBeNull();
    // "Never" rows never follow the switch; the summary line describes the switch, not its state (spec: States)
    expect(within(within(rt).getByText("Delete a stored response").closest("tr")!).getByText("Never")).toBeInTheDocument();
    expect(card().querySelectorAll(".lmp-ln")[1].querySelector(".lmp-st")!.textContent).toBe("With Manage models");

    await waitFor(() => expect(load).toBeEnabled());
    fireEvent.click(load);
    await waitFor(() => expect(writes().at(-1)?.body).toEqual({ allow_load: false }));
    await waitFor(() => expect(managed()).toEqual(["Needs switch", "Needs switch", "Needs switch"]));
  });

  it("bug 7 Nov: liveRouteStatus maps only `switch`, and only while allow_load is on", () => {
    expect(liveRouteStatus("switch", true)).toBe("forwarded");
    expect(liveRouteStatus("switch", false)).toBe("switch");
    expect(liveRouteStatus("never", true)).toBe("never");
    expect(liveRouteStatus("forwarded", false)).toBe("forwarded");
  });

  it("66b: the disclosure is closed at first, reached by Tab, and opens and closes on its own", async () => {
    // A native <details>/<summary>: the browser opens it on Enter and Space. jsdom doesn't simulate those keys on a
    // summary, so this pins Tab reach + activation; tools/p66-built.cjs presses the real keys in Chromium.
    const user = userEvent.setup();
    mockApi({ "GET /api/lm-proxy": () => json(withTable()) });
    render(<LmProxyCard />);
    const summary = (await screen.findByText("Show every route (19)")).closest("summary")!;
    const det = summary.closest("details")!;
    expect(det.open).toBe(false);
    expect(summary.parentElement).toBe(det);
    expect(det.querySelector("summary")).toBe(summary); // the first summary is the one the browser activates
    // Tab from an earlier control (the Allowed row's Edit) lands on the summary: no tabindex of its own
    expect(summary.hasAttribute("tabindex")).toBe(false);
    screen.getByRole("button", { name: "Edit" }).focus();
    let hops = 0;
    while (document.activeElement !== summary && hops++ < 20) await user.tab();
    expect(summary).toHaveFocus();
    await user.click(summary);
    expect(det.open).toBe(true);
    expect(screen.getByRole("table", { name: "What the proxy forwards to LM Studio" })).toBeVisible();
    await user.click(summary);
    expect(det.open).toBe(false);
    expect(summary).toHaveFocus();
  });

  it("an older backend without routes.table keeps the old three Passed-through lines", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state()) });
    render(<LmProxyCard />);
    expect(await screen.findByText("Passed through")).toBeInTheDocument();
    expect(screen.queryByText("Serves")).toBeNull();
    expect(screen.queryByText(/Show every route/)).toBeNull();
    expect(card()).toHaveTextContent("Plus the model list (/v1/models), /v1/completions and LM Studio's read-only model info.");
    expect(card()).toHaveTextContent("Download, delete and settings are never passed through, and neither is LM Studio's own chat (/api/v1/chat).");
  });

  it("66f: the Other apps row has the address without /v1, its own Copy and the hint", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(withTable()) });
    render(<LmProxyCard />);
    const copy = await screen.findByRole("button", { name: "Copy the LM Studio address" });
    const row = copy.closest(".ha-cp")!;
    expect(within(row as HTMLElement).getByText("Other apps")).toBeInTheDocument();
    expect(row.querySelector("code")!.textContent).toBe("http://192.168.1.50:10320");
    expect(row.querySelector("code")!.textContent).not.toMatch(/\/v1/);
    expect(screen.getByRole("button", { name: "Copy URL" }).closest(".ha-cp")!.querySelector("code")!.textContent).toBe("http://192.168.1.50:10320/v1");
    expect(screen.getByText("Point any LM Studio or OpenAI client here (OpenAI clients add /v1). Same API key.")).toBeInTheDocument();
  });

  it("66f: no Other apps row when it would repeat the Home Assistant URL (a url_hint without /v1)", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(withTable({ url_hint: "http://192.168.1.50:10320" })) });
    render(<LmProxyCard />);
    expect(await screen.findByRole("button", { name: "Copy URL" })).toBeInTheDocument();
    expect(screen.queryByText("Other apps")).toBeNull();
    expect(screen.queryByText(/Point any LM Studio or OpenAI client here/)).toBeNull();
  });

  it("66b / S3: the route table keeps explicit table roles for the phone layout", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(withTable()) });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByText("Show every route (19)"));
    const rt = screen.getByRole("table", { name: "What the proxy forwards to LM Studio" });
    expect(rt).toHaveAttribute("role", "table");
    expect(rt.querySelectorAll('[role="rowgroup"]')).toHaveLength(6); // thead + 5 groups
    expect(rt.querySelectorAll('tr:not([role="row"]), td:not([role="cell"])')).toHaveLength(0);
    expect(within(rt).getAllByRole("columnheader")).toHaveLength(3);
    expect(within(rt).getAllByRole("rowheader")).toHaveLength(5);
    expect(within(rt).getAllByRole("cell")).toHaveLength(19 * 3);
  });

  it("66f: no Other apps row while only this machine can reach the proxy", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(withTable({ bind: "127.0.0.1" })) });
    render(<LmProxyCard />);
    expect(await screen.findByText(/Turn on Network access first/)).toBeInTheDocument();
    expect(screen.queryByText("Other apps")).toBeNull();
    expect(screen.queryByRole("button", { name: "Copy the LM Studio address" })).toBeNull();
  });

  it("66f: Recent requests name every new route, and a refused download reads Manage models is off", async () => {
    const recent = [
      ...NEW_KEYS.map(([route], i) => rq({ route, at: `2026-11-02T09:${String(10 + i).padStart(2, "0")}:00` })),
      // the ring records a refused load / unload / download under its real route key (load / unload / download), outcome `load_disabled`
      rq({ route: "blocked", method: "POST", outcome: "load_disabled", status: 404, model: null, stream: false, first_byte_ms: null, duration_ms: 1 }),
      rq({ route: "response_delete", method: "DELETE", outcome: "blocked", status: 404, model: null, stream: false, first_byte_ms: null, duration_ms: 1 }),
    ];
    mockApi({ "GET /api/lm-proxy": () => json(withTable({ recent })) });
    const { container } = render(<LmProxyCard />);
    await screen.findByText("Recent requests");
    const cells = [...container.querySelectorAll(".lmp-rq tbody td:nth-child(3)")].map((td) => td.textContent);
    expect(cells).toEqual([...NEW_KEYS.map(([, w]) => w), "Not passed through", "Delete response"]);
    expect(cells).not.toContain("Other");
    const refused = [...container.querySelectorAll(".lmp-rq tbody tr")].at(-2)!;
    expect(refused.querySelector(".tres")!.textContent).toBe("Refused · Manage models is off");
    expect([...container.querySelectorAll(".lmp-rq tbody tr")].at(-1)!.querySelector(".tres")!.textContent).toBe("Refused · not passed through");
  });
});

describe("#66 at 390 px: nothing scrolls the page sideways", () => {
  // jsdom has no layout; the rules that keep the table inside 390 px are pinned here, and the captures measure
  // scrollWidth == 390 in a real browser (tools/p66-built.cjs).
  const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
  const phone = css.slice(css.indexOf("/* #66 (approved 2026-10-31)"), css.indexOf("/* #65a/65c (approved 2026-10-30)"));

  it("the status column folds under the line, the table stacks and route paths wrap", () => {
    expect(phone).toMatch(/@container syscard \(max-width: 760px\)\{/);
    expect(phone).toMatch(/\.ha \.lmp-ln\{grid-template-columns:minmax\(0,1fr\);gap:1px\}/);
    expect(phone).toMatch(/\.ha \.lmp-rt,\.ha \.lmp-rt tbody\{display:block;width:100%\}/);
    // S3: the column headers stay in the accessibility tree (visually hidden, never display:none)
    expect(phone).toMatch(/\.ha \.lmp-rt thead\{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect\(0 0 0 0\)/);
    expect(phone).not.toMatch(/lmp-rt thead\{display:none\}/);
    expect(phone).toMatch(/\.ha \.lmp-rt tr:not\(\.g\)\{display:grid;grid-template-columns:minmax\(0,1fr\) max-content/);
    expect(phone).toMatch(/\.ha \.lmp-rt code\{[^}]*overflow-wrap:anywhere/);
    expect(phone).toMatch(/\.ha \.lmp-tw\{[^}]*overflow:hidden/);
  });

  it("the disclosure is a 44 px target on a phone and 32 px on a desktop", () => {
    expect(phone).toMatch(/\.ha \.lmp-det>summary\{[^}]*min-height:32px/);
    expect(phone).toMatch(/\.ha \.lmp-det>summary\{min-height:44px\}/);
  });
});

describe("bug 7 Nov: the switches take a click or tap anywhere on the visible track (iPad Safari)", () => {
  // WebKit lays out an absolutely positioned checkbox like a replaced element: with `inset: 0` alone it stayed at its
  // own 12x12 size in the top-left corner of the 44x30 `.sw2`, so `elementFromPoint` at the track's centre was the
  // span and a click there did nothing (tools/lmp-switch-click.cjs measured it in Playwright WebKit). jsdom has no
  // layout, so the rule and the markup it relies on are pinned here; the script clicks the real switch.
  const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
  const rule = (sel: string) => {
    const m = css.match(new RegExp(`(?:^|\\n)${sel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")} \\{([^}]*)\\}`));
    return m ? m[1] : "";
  };

  it("the hidden input fills the whole hit area by an explicit size, not by inset alone", () => {
    const input = rule(".sw2 input");
    expect(input).toMatch(/position: absolute/);
    expect(input).toMatch(/inset: 0/);
    expect(input).toMatch(/width: 100%/);
    expect(input).toMatch(/height: 100%/);
    expect(input).toMatch(/(?:^|[ ;])appearance: none/);
    expect(input).toMatch(/opacity: 0/);
    expect(rule(".sw2")).toMatch(/position: relative/);
    // the drawn track never takes the click itself
    expect(rule(".sw2 i")).toMatch(/pointer-events: none/);
  });

  it("every switch on the card is the input first, then the drawn track, inside one .sw2", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(withTable({})) });
    const { container } = render(<LmProxyCard />);
    await screen.findByRole("checkbox", { name: "Manage models" });
    const boxes = [...container.querySelectorAll<HTMLInputElement>("#ha-proxy input[type=checkbox]")];
    expect(boxes.map((b) => b.getAttribute("aria-label") ?? b.labels?.[0]?.textContent)).toEqual(["LM Studio proxy on", "Manage models", "MCP servers"]);
    for (const b of boxes) {
      expect(b.parentElement).toHaveClass("sw2");
      expect(b.nextElementSibling?.tagName).toBe("I");
      expect(b.parentElement!.children).toHaveLength(2);
    }
  });
});

describe("#69 live updates: the allowed addresses editor (69a)", () => {
  it("keeps your list when the allowlist changes elsewhere, says so, and Reload shows theirs", async () => {
    let st = state();
    mockApi({ "GET /api/lm-proxy": () => json(st) });
    render(<LmProxyCard active haAddrs={["192.168.1.60"]} />);
    await screen.findByText("Home Assistant only");
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Add an address" }), { target: { value: "192.168.1.0/24" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    st = state({ allow: ["192.168.1.60", "192.168.1.77"] });
    emitChange("lm_proxy");
    expect(await screen.findByText(/Allowed addresses has a new value\. Save keeps your Allowed addresses; Reload shows theirs\./)).toBeInTheDocument();
    expect(screen.getByText("192.168.1.0/24")).toBeInTheDocument(); // your draft is kept
    fireEvent.click(screen.getByRole("button", { name: /^Reload the allowed addresses/ }));
    await waitFor(() => expect(screen.queryByText("192.168.1.0/24")).toBeNull());
    expect(screen.getByText("192.168.1.77")).toBeInTheDocument();
    expect(screen.getByText("Reloaded · new values shown")).toBeInTheDocument();
  });
});
