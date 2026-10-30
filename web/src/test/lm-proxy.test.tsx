/**
 * #56n / #56n3 / #64a–h — the LM Studio conversation proxy card (System → Connections) and lib/lmproxy.
 * Every request is a fake: no backend, no LM Studio, no provider, no paid call. [sample] data only
 * (laptop 192.168.1.50, Home Assistant 192.168.1.60, an unknown device 192.168.1.77).
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ProxyRecent, ProxyState, ProxyTest } from "../api/types";
import { LmProxyCard } from "../components/LmProxy";
import {
  createdText,
  haUrl,
  maskedKey,
  patchError,
  proxyOutcome,
  proxyPill,
  reasonStrip,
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
const card = () => screen.getByRole("region", { name: "Conversation proxy (LM Studio)" });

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
    expect(words("load_disabled").text).toBe("Refused · Load and unload is off");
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

describe("Conversation proxy card", () => {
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
    fireEvent.click(screen.getByRole("checkbox", { name: "Conversation proxy on" }));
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

  it("64d: Test → passed line; LM Studio down → the API sentence + Open Wording; model missing → Pick a model", async () => {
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
    expect(within(line).getByRole("link", { name: "Open Wording" })).toHaveAttribute("href", "#/system?tab=text");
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

  it("64b: port_reserved → Change… opens Network access; port_is_lmstudio → Open Wording", async () => {
    const onNetwork = vi.fn();
    mockApi({ "GET /api/lm-proxy": () => json(state({ state: "error", reason: "port_reserved" })) });
    const { unmount } = render(<LmProxyCard onNetwork={onNetwork} />);
    fireEvent.click(await screen.findByRole("button", { name: "Change…" }));
    expect(onNetwork).toHaveBeenCalledOnce();
    unmount();
    mockApi({ "GET /api/lm-proxy": () => json(state({ state: "error", reason: "port_is_lmstudio" })) });
    render(<LmProxyCard />);
    const strip = (await screen.findByText(/is LM Studio's own port/)).closest(".ha-why")!;
    expect(within(strip as HTMLElement).getByRole("link", { name: "Open Wording" })).toBeInTheDocument();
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
    expect(within(table).getByText("Refused · Load and unload is off")).toBeInTheDocument();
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
    expect(await screen.findByText("System → Wording uses another source now.")).toBeInTheDocument();
    expect(screen.getByText("The LM Studio address in Wording has a user name and password in it.")).toBeInTheDocument();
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
    const load = await screen.findByRole("checkbox", { name: "Load and unload" });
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

  it("polls every 10 s while the tab is open, never while it is closed", async () => {
    vi.useFakeTimers();
    try {
      mockApi({ "GET /api/lm-proxy": () => json(state()) });
      const { rerender } = render(<LmProxyCard active />);
      await act(async () => { await vi.advanceTimersByTimeAsync(0); });
      const n0 = calls.length;
      await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
      expect(calls.length).toBe(n0 + 1);
      rerender(<LmProxyCard active={false} />);
      await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
      expect(calls.length).toBe(n0 + 1);
    } finally {
      vi.useRealTimers();
    }
  });
});
