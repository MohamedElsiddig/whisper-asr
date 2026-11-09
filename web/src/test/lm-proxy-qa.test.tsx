/**
 * #64a–h independent QA (qa-engineer, 2026-10-30): the LM Studio proxy card against the real backend contract
 * (app/src/whisper_app/lm_proxy_api.py + lm_proxy.py, docs/API-CONTRACT.md "LM Studio conversation proxy").
 * Covers: the first-key-on-enable shape, 404 for an old app, load errors + Retry, the key never persisted (storage,
 * console, URL, cache), Copy, polling (10 s, active only, hidden tab, during a write, stops on unmount), toggle races,
 * allowlist edits (CIDR / IPv6 / duplicates / Allow any confirm / server 422), focus after confirm / rotate, the
 * Test result live region. Every request is a fake: no backend, no LM Studio, no provider, no paid call.
 * [sample] data only (laptop 192.168.1.50, Home Assistant 192.168.1.60).
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ProxyState, ProxyTest } from "../api/types";
import { LmProxyCard } from "../components/LmProxy";
import { CHANGE_DEBOUNCE_MS } from "../api/changes";
import { emitChange, setTabHidden } from "./changeFeed";
import { haUrl, proxyLocalOnly } from "../lib/lmproxy";

const KEY = "lmp_Q7dK2xV9pLm4Rt8Nc1Wz5Hs0Jy3Ab6UeFgTi4Ro3f9a"; // [sample] lmp_ + 43
const KEY2 = "lmp_Zz9Yy8Xx7Ww6Vv5Uu4Tt3Ss2Rr1Qq0Pp9Oo8Nn7b2c4"; // [sample]
const LIMITS = { max_concurrent: 4, max_body_mb: 8, first_byte_sec: 120, idle_sec: 60, max_sec: 600, write_stall_sec: 30, body_sec: 30 };

const state = (o: Partial<ProxyState> = {}): ProxyState => ({
  enabled: true,
  state: "listening",
  reason: null,
  port: 10320,
  bind: "192.168.1.50",
  published: true,
  url_hint: "http://192.168.1.50:10320/v1",
  upstream: { base_url: "host.docker.internal:1234", token_set: false, token_applies: false },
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
const okTest = (o: Partial<ProxyTest> = {}): ProxyTest => ({ listening: true, upstream_ok: true, models: ["qwen3.8-4b"], auth: null, latency_ms: 40, error: null, ...o });
/** The backend's 422 body (`_error` in lm_proxy_api.py): `{error, detail, code, field}`. */
const e422 = (code: string, field: string, msg: string) => json({ error: msg, detail: msg, code, field }, 422);

type Handler = (body: any) => Response | Promise<Response>;
const json = (b: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json", ...headers } });
type Call = { method: string; url: string; body: any; init?: RequestInit };
let calls: Call[] = [];
function mockApi(routes: Record<string, Handler>) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ method, url, body, init });
      const h = routes[`${method} ${url}`];
      if (!h) return json({ error: "not found", detail: "not found" }, 404);
      return h(body);
    }),
  );
}
const writes = () => calls.filter((c) => c.method !== "GET").map(({ method, url, body }) => ({ method, url, body }));
const gets = () => calls.filter((c) => c.method === "GET");
function deferred<T>() {
  let resolve!: (v: T) => void;
  const p = new Promise<T>((r) => (resolve = r));
  return { p, resolve };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
  localStorage.clear();
  sessionStorage.clear();
});

describe("contract: first key on enable, old app, load errors", () => {
  it("PATCH enabled:true answering `key` as a string (the real shape) → key shown once, hint = last 4, created_at from the follow-up GET", async () => {
    let s = state({ enabled: false, state: "off", key: { set: false, hint: null, created_at: null } });
    mockApi({
      "GET /api/lm-proxy": () => json(s),
      "PATCH /api/lm-proxy": () => {
        s = state({ key: { set: true, hint: KEY.slice(-4), created_at: "2026-10-30T14:02:00" } });
        // lm_proxy_api.patch: out = state(); out["key"] = created  → the key object is REPLACED by the string
        return json({ ...s, key: KEY }, 200, { "Cache-Control": "no-store" });
      },
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "LM Studio proxy on" }));
    expect(await screen.findByText(KEY)).toBeInTheDocument();
    // the follow-up GET fills created_at; nothing renders "[object Object]" or the raw key in the masked slot
    await waitFor(() => expect(gets().length).toBeGreaterThanOrEqual(2));
    expect(document.body.textContent).not.toContain("[object Object]");
    expect(screen.getByText("lmp_Q7dK…3f9a")).toBeInTheDocument();
  });

  it("a second switch-on (key already set) answers plain state → no key shown, masked only", async () => {
    let s = state({ enabled: false, state: "off" });
    mockApi({
      "GET /api/lm-proxy": () => json(s),
      "PATCH /api/lm-proxy": () => ((s = state()), json(s)),
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "LM Studio proxy on" }));
    expect(await screen.findByText("lmp_••••3f9a")).toBeInTheDocument();
    expect(screen.queryByText(/Shown once/)).toBeNull();
  });

  it("an old app (GET 404 JSON from the SPA fallback) → 'Not available in this app version', no writes, switch disabled", async () => {
    mockApi({});
    render(<LmProxyCard />);
    expect(await screen.findByText(/Not available in this app version/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "LM Studio proxy on" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /^(Retry|Try again)$/ })).toBeNull();
    expect(writes()).toEqual([]);
  });

  it("a 200 that is not ProxyState (e.g. a proxy page) is treated as missing, not crashed", async () => {
    mockApi({ "GET /api/lm-proxy": () => json({ hello: 1 }) });
    render(<LmProxyCard />);
    expect(await screen.findByText(/Not available in this app version/)).toBeInTheDocument();
  });

  it("a 500 → 'Couldn't read the proxy' + Try again (#71-11), which reads again and recovers", async () => {
    let fail = true;
    mockApi({ "GET /api/lm-proxy": () => (fail ? json({ error: "boom", detail: "boom" }, 500) : json(state())) });
    render(<LmProxyCard />);
    expect(await screen.findByText("Couldn't read the proxy.")).toBeInTheDocument();
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Listening · :10320")).toBeInTheDocument();
  });

  it("422 model_required (real body) → the words under the select, not a generic red line", async () => {
    mockApi({
      "GET /api/lm-proxy": () => json(state()),
      "POST /api/lm-proxy/test": () => json(okTest()),
      "PATCH /api/lm-proxy": () => e422("model_required", "model", "pick the model to always use"),
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("radio", { name: "Always use:" }));
    const msg = await screen.findByText("Pick the model to always use.");
    expect(msg.closest("[role=alert]")).not.toBeNull();
    expect(screen.queryByText("pick the model to always use")).toBeNull();
    expect(screen.getByRole("combobox", { name: "LM Studio model" })).toHaveAttribute("aria-describedby", msg.closest("[id]")!.id);
  });

  it("422 bad_model (real body) → the allowed-characters sentence", async () => {
    mockApi({
      "GET /api/lm-proxy": () => json(state({ model_mode: "fixed", model: "qwen3.8-4b" })),
      "POST /api/lm-proxy/test": () => json(okTest({ models: ["qwen3.8-4b", "other"] })),
      "PATCH /api/lm-proxy": () => e422("bad_model", "model", "model must be 1-200 of letters, digits and . _ : @ / -"),
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    await screen.findByText("Test passed");
    fireEvent.change(screen.getByRole("combobox", { name: "LM Studio model" }), { target: { value: "other" } });
    expect(await screen.findByText(/letters, digits and \. _ : @ \/ - only/)).toBeInTheDocument();
  });

  it("Test request fails (500) → 'couldn't run the test' line; a 403 cross-site refusal is shown in words", async () => {
    mockApi({
      "GET /api/lm-proxy": () => json(state()),
      "POST /api/lm-proxy/test": () => json({ error: "cross-site request refused", detail: "cross-site request refused" }, 403),
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    expect(await screen.findByText(/couldn't run the test/)).toBeInTheDocument();
  });
});

describe("the key is never persisted or leaked", () => {
  it("not in storage, console, any request URL; writes use cache: no-store; gone after switch-off and remount", async () => {
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(console, m).mockImplementation(() => undefined));
    let s = state({ enabled: false, state: "off", key: { set: false, hint: null, created_at: null } });
    mockApi({
      "GET /api/lm-proxy": () => json(s),
      "PATCH /api/lm-proxy": (b) => {
        const first = !s.key.set && b.enabled;
        s = state({ ...s, ...b, state: b.enabled ? "listening" : "off", key: { set: true, hint: "3f9a", created_at: "2026-10-30T14:02:00" } });
        return json(first ? { ...s, key: KEY } : s);
      },
      "POST /api/lm-proxy/key": () => json({ key: KEY2, key_hint: "7b2c4".slice(-4), created_at: "2026-10-30T15:00:00" }),
    });
    const { unmount } = render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "LM Studio proxy on" }));
    expect(await screen.findByText(KEY)).toBeInTheDocument();
    // rotate → the new key replaces the old one in the DOM
    fireEvent.click(screen.getByRole("button", { name: "Rotate key" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Make a new key" }));
    expect(await screen.findByText(KEY2)).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(KEY);

    for (const c of calls) {
      expect(c.url).not.toContain("lmp_");
      if (c.method !== "GET") expect(c.init?.cache).toBe("no-store");
      if (c.body) expect(JSON.stringify(c.body)).not.toContain("lmp_");
    }
    expect(gets().every((c) => c.init?.cache === "no-store")).toBe(true);
    expect(location.href).not.toContain("lmp_");
    expect(JSON.stringify({ ...localStorage })).not.toContain("lmp_");
    expect(JSON.stringify({ ...sessionStorage })).not.toContain("lmp_");
    for (const sp of spies) for (const args of sp.mock.calls) expect(JSON.stringify(args)).not.toContain("lmp_");

    // switching off drops the shown-once key from the card
    fireEvent.click(screen.getByRole("checkbox", { name: "LM Studio proxy on" }));
    await waitFor(() => expect(document.body.textContent).not.toContain(KEY2));
    fireEvent.click(screen.getByRole("checkbox", { name: "LM Studio proxy on" }));
    expect(await screen.findByText("lmp_••••3f9a")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(KEY2);
    unmount();
    expect(document.body.textContent).not.toContain("lmp_Q7");
  });

  it("Copy copies the FULL key (not the shortened HA-block text) and the URL; announces 'Copied'", async () => {
    const writeText = vi.fn(async () => undefined);
    vi.stubGlobal("isSecureContext", true);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    let s = state({ enabled: false, state: "off", key: { set: false, hint: null, created_at: null } });
    mockApi({
      "GET /api/lm-proxy": () => json(s),
      "PATCH /api/lm-proxy": () => ((s = state()), json({ ...s, key: KEY })),
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "LM Studio proxy on" }));
    await screen.findByText(KEY);
    const [btnKeyRow, btnHaBlock] = screen.getAllByRole("button", { name: "Copy API key" });
    await act(async () => { fireEvent.click(btnHaBlock); });
    expect(writeText).toHaveBeenLastCalledWith(KEY);
    await act(async () => { fireEvent.click(btnKeyRow); });
    expect(writeText).toHaveBeenLastCalledWith(KEY);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Copy URL" })); });
    expect(writeText).toHaveBeenLastCalledWith("http://192.168.1.50:10320/v1");
    expect(screen.getAllByText("Copied to clipboard").length).toBeGreaterThan(0);
  });
});

describe("polling", () => {
  it("#69: reads on an lm_proxy change while active (no timer poll); a hidden tab waits; nothing after unmount", async () => {
    vi.useFakeTimers();
    mockApi({ "GET /api/lm-proxy": () => json(state()) });
    const { unmount } = render(<LmProxyCard active />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(gets().length).toBe(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
    expect(gets().length).toBe(1); // the 10 s poll is gone
    emitChange("lm_proxy");
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(gets().length).toBe(2);
    const restore = setTabHidden(true);
    emitChange("lm_proxy");
    await act(async () => { await vi.advanceTimersByTimeAsync(5_000); });
    expect(gets().length).toBe(2);
    restore(); // visible again: the stale card reads once
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(gets().length).toBe(3);
    unmount();
    emitChange("lm_proxy");
    await act(async () => { await vi.advanceTimersByTimeAsync(5_000); });
    expect(gets().length).toBe(3);
  });

  it("an inactive card reads once (first paint), never polls, and reads at once when the tab becomes active", async () => {
    vi.useFakeTimers();
    mockApi({ "GET /api/lm-proxy": () => json(state()) });
    const { rerender } = render(<LmProxyCard active={false} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(40_000); });
    expect(gets().length).toBe(1);
    rerender(<LmProxyCard active />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(gets().length).toBe(2);
  });

  it("no read while a write is in flight; the event is read once it settles (W1)", async () => {
    vi.useFakeTimers();
    const d = deferred<Response>();
    mockApi({ "GET /api/lm-proxy": () => json(state()), "PATCH /api/lm-proxy": () => d.p });
    render(<LmProxyCard active />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    fireEvent.click(screen.getByRole("checkbox", { name: "MCP servers" }));
    const n = gets().length;
    emitChange("lm_proxy"); // #69: a change event while the write is in flight reads nothing
    await act(async () => { await vi.advanceTimersByTimeAsync(35_000); });
    expect(gets().length).toBe(n);
    await act(async () => { d.resolve(json(state({ allow_mcp: true }))); await vi.advanceTimersByTimeAsync(0); });
    // W1: the event that arrived during the write is read once it settles — no second event needed.
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(gets().length).toBe(n + 1);
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
    expect(gets().length).toBe(n + 1); // and only once
  });

  it("a slow poll answer that lands after a toggle never undoes it", async () => {
    vi.useFakeTimers();
    let slow: ReturnType<typeof deferred<Response>> | null = null;
    mockApi({
      "GET /api/lm-proxy": () => (slow ? slow.p : json(state())),
      "PATCH /api/lm-proxy": () => json(state({ enabled: false, state: "off" })),
    });
    render(<LmProxyCard active />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    slow = deferred<Response>();
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); }); // poll starts, hangs
    const sw = screen.getByRole("checkbox", { name: "LM Studio proxy on" });
    await act(async () => { fireEvent.click(sw); await vi.advanceTimersByTimeAsync(0); });
    expect(sw).not.toBeChecked();
    await act(async () => { slow!.resolve(json(state())); await vi.advanceTimersByTimeAsync(0); }); // stale "enabled"
    expect(screen.getByRole("checkbox", { name: "LM Studio proxy on" })).not.toBeChecked();
  });
});

describe("toggle races", () => {
  it("rapid on/off: the switch is disabled while the first PATCH is in flight, so only one write goes out", async () => {
    const d = deferred<Response>();
    mockApi({ "GET /api/lm-proxy": () => json(state({ enabled: false, state: "off" })), "PATCH /api/lm-proxy": () => d.p });
    render(<LmProxyCard />);
    // The switch is rendered (disabled) while the first read is pending: wait for the loaded, enabled one, or a click
    // under a busy full suite lands before the state does and sends nothing (the old flake).
    const sw = await screen.findByRole("checkbox", { name: "LM Studio proxy on" });
    await waitFor(() => expect(sw).toBeEnabled());
    expect(sw).not.toBeChecked();
    fireEvent.click(sw);
    const sw2 = screen.getByRole("checkbox", { name: "LM Studio proxy on" });
    expect(sw2).toBeDisabled(); // jsdom still dispatches clicks to a disabled input; a browser does not (checked in Playwright)
    expect(writes()).toEqual([{ method: "PATCH", url: "/api/lm-proxy", body: { enabled: true } }]);
    await act(async () => { d.resolve(json(state())); });
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "LM Studio proxy on" })).toBeEnabled());
    expect(screen.getByRole("checkbox", { name: "LM Studio proxy on" })).toBeChecked();
  });

  it("a failed switch-on (500) reverts to the server's state and says why", async () => {
    mockApi({
      "GET /api/lm-proxy": () => json(state({ enabled: false, state: "off" })),
      "PATCH /api/lm-proxy": () => json({ error: "database is locked", detail: "database is locked" }, 500),
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "LM Studio proxy on" }));
    expect(await screen.findByText("database is locked")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "LM Studio proxy on" })).not.toBeChecked());
  });

  // QA B6 (fixed): only the newest write's answer is applied; a dropped one is reconciled by one read.
  it("switching off while another write (MCP) is still in flight: the late MCP answer must not switch the card back on", async () => {
    const mcp = deferred<Response>();
    let s = state();
    mockApi({
      "GET /api/lm-proxy": () => json(s),
      "PATCH /api/lm-proxy": (b) => {
        if ("allow_mcp" in b) return mcp.p; // answered with the state as it was when the server handled it
        s = state({ ...s, enabled: false, state: "off" });
        return json(s);
      },
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "MCP servers" }));
    const sw = screen.getByRole("checkbox", { name: "LM Studio proxy on" });
    expect(sw).toBeEnabled(); // the master switch is not locked by another write
    fireEvent.click(sw);
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "LM Studio proxy on" })).not.toBeChecked());
    await act(async () => { mcp.resolve(json(state({ allow_mcp: true }))); });
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "LM Studio proxy on" })).not.toBeChecked());
  });
});

describe("allowlist edits", () => {
  const open = async (o: Partial<ProxyState> = {}, patch?: Handler) => {
    mockApi({ "GET /api/lm-proxy": () => json(state(o)), "PATCH /api/lm-proxy": patch ?? ((b) => json(state({ ...o, ...b }))) });
    render(<LmProxyCard haAddrs={["192.168.1.60"]} />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    return screen.getByRole("textbox", { name: "Add an address" });
  };

  it("accepts IPv4, IPv4 CIDR and IPv6; refuses /33, 256.x, a host name; ignores a duplicate; Enter adds", async () => {
    const box = await open();
    for (const bad of ["192.168.1.0/33", "256.1.1.1", "ha.local", "192.168.1.60/24/1"]) {
      fireEvent.change(box, { target: { value: bad } });
      fireEvent.keyDown(box, { key: "Enter" });
      expect(screen.getByRole("alert")).toHaveTextContent("Use an IP address or a range (CIDR)");
      expect(box).toHaveAttribute("aria-invalid", "true");
    }
    // typing clears the error
    fireEvent.change(box, { target: { value: "10.0.0.0/8" } });
    expect(box).toHaveAttribute("aria-invalid", "false");
    fireEvent.keyDown(box, { key: "Enter" });
    fireEvent.change(box, { target: { value: "fd00::/64" } });
    fireEvent.keyDown(box, { key: "Enter" });
    fireEvent.change(box, { target: { value: "192.168.1.60" } }); // duplicate
    fireEvent.keyDown(box, { key: "Enter" });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes()).toEqual([{ method: "PATCH", url: "/api/lm-proxy", body: { allow: ["192.168.1.60", "10.0.0.0/8", "fd00::/64"], allow_any: false } }]));
  });

  it("Remove a chip, Cancel writes nothing", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Remove 192.168.1.60" }));
    expect(screen.queryByRole("button", { name: "Remove 192.168.1.60" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(writes()).toEqual([]);
    expect(screen.getByText("192.168.1.60")).toBeInTheDocument();
  });

  it("server 422 bad_allow while editing → the words in the editor, editor stays open", async () => {
    await open({}, () => e422("bad_allow", "allow", "allow must be a list of at most 32 IPs or networks (CIDR)"));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Use IP addresses or ranges (CIDR), at most 32.")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Add an address" })).toBeInTheDocument();
  });

  // QA B2 (fixed)
  it("an address typed but not yet 'Add'ed is not silently dropped by Save", async () => {
    const box = await open();
    fireEvent.change(box, { target: { value: "192.168.1.70" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes().length + screen.queryAllByRole("alert").length).toBeGreaterThan(0));
    const w = writes()[0];
    // either it is included, or Save refuses with a message — never a silent drop
    if (w) expect(w.body.allow).toContain("192.168.1.70");
  });

  // QA B1 (fixed)
  it("ticking 'Allow any address on my network' in the editor asks first (like the listener form, 56f)", async () => {
    await open();
    fireEvent.click(screen.getByRole("checkbox", { name: "Allow any address on my network" }));
    expect(screen.queryByRole("alertdialog")).not.toBeNull();
  });

  it("strip 'Allow any address…': Escape and Cancel write nothing; confirm sends allow_any: true only", async () => {
    mockApi({
      "GET /api/lm-proxy": () => json(state({ state: "error", reason: "needs_allowlist", allow: [] })),
      "PATCH /api/lm-proxy": (b) => json(state({ ...b, allow: [], warnings: ["lan_open"] })),
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Allow any address…" }));
    let dlg = screen.getByRole("alertdialog");
    expect(within(dlg).getByRole("button", { name: "Cancel" })).toHaveFocus();
    fireEvent.keyDown(dlg, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Allow any address…" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Cancel" }));
    expect(writes()).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Allow any address…" }));
    dlg = screen.getByRole("alertdialog");
    fireEvent.click(within(dlg).getByRole("button", { name: "Allow any address" }));
    await waitFor(() => expect(writes()).toEqual([{ method: "PATCH", url: "/api/lm-proxy", body: { allow_any: true } }]));
    expect(await screen.findByText("Any device on your network can use the proxy")).toBeInTheDocument();
  });

  // QA B3 (fixed)
  it("focus returns to the opener after Cancel / Escape on the Allow-any confirm", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state({ state: "error", reason: "needs_allowlist", allow: [] })) });
    render(<LmProxyCard />);
    const opener = await screen.findByRole("button", { name: "Allow any address…" });
    opener.focus();
    fireEvent.click(opener);
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Allow any address…" })).toHaveFocus());
  });

  // QA B4 (fixed)
  it("a refused 'Add 192.168.1.60' from the strip (editor closed) still shows why", async () => {
    mockApi({
      "GET /api/lm-proxy": () => json(state({ state: "error", reason: "needs_allowlist", allow: [] })),
      "PATCH /api/lm-proxy": () => e422("bad_allow", "allow", "allow must be a list of at most 32 IPs or networks (CIDR)"),
    });
    render(<LmProxyCard haAddrs={["192.168.1.60"]} />);
    fireEvent.click(await screen.findByRole("button", { name: "Add 192.168.1.60" }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(await screen.findByText("Use IP addresses or ranges (CIDR), at most 32.")).toBeInTheDocument();
  });
});

describe("accessibility", () => {
  it("every control has a name; radios share one group per card", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state()) });
    render(<><LmProxyCard /></>);
    await screen.findByText("Listening · :10320");
    for (const el of screen.getAllByRole("checkbox")) expect(el).toHaveAccessibleName();
    for (const el of screen.getAllByRole("button")) expect(el).toHaveAccessibleName();
    const radios = screen.getAllByRole("radio") as HTMLInputElement[];
    expect(radios).toHaveLength(2);
    expect(new Set(radios.map((r) => r.name)).size).toBe(1);
    expect(screen.getByRole("combobox", { name: "LM Studio model" })).toBeInTheDocument();
  });

  it("Rotate: Cancel and Escape put focus back on Rotate key; after Make a new key focus is on Rotate key", async () => {
    mockApi({
      "GET /api/lm-proxy": () => json(state()),
      "POST /api/lm-proxy/key": () => json({ key: KEY, key_hint: "3f9a", created_at: "2026-10-30T15:00:00" }),
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Rotate key" }));
    expect(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Cancel" })).toHaveFocus();
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Rotate key" })).toHaveFocus());
    fireEvent.click(screen.getByRole("button", { name: "Rotate key" }));
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });
    await waitFor(() => expect(screen.getByRole("button", { name: "Rotate key" })).toHaveFocus());
    expect(screen.getByRole("button", { name: "Rotate key" })).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(screen.getByRole("button", { name: "Rotate key" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Make a new key" }));
    await screen.findByText(KEY);
    await waitFor(() => expect(screen.getByRole("button", { name: "Rotate key" })).toHaveFocus());
  });

  it("the Test result line is a polite live region (role=status) carrying the result text", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state()), "POST /api/lm-proxy/test": () => json(okTest()) });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    expect(screen.getByRole("button", { name: "Testing…" })).toHaveAttribute("aria-busy", "true");
    const line = (await screen.findByText("Test passed")).closest("[role=status]");
    expect(line).not.toBeNull();
    expect(line).toHaveTextContent("listening on :10320");
  });

  // QA B5 (fixed)
  it("the Test live region exists BEFORE the result arrives (a region inserted with its text is often not announced)", async () => {
    const d = deferred<Response>();
    mockApi({ "GET /api/lm-proxy": () => json(state()), "POST /api/lm-proxy/test": () => d.p });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    const regionBefore = document.querySelector("#ha-proxy [role=status]");
    await act(async () => { d.resolve(json(okTest())); });
    const line = (await screen.findByText("Test passed")).closest("[role=status]");
    expect(regionBefore).not.toBeNull();
    expect(line).toBe(regionBefore);
  });
});

describe("lib edges vs the backend", () => {
  it("haUrl: a 0.0.0.0 bind uses Home Assistant's address (IPv6 bracketed); loopback / unpublished → null", () => {
    const s = { url_hint: "http://0.0.0.0:10320/v1", bind: "0.0.0.0", port: 10320, published: true };
    expect(haUrl(s, "192.168.1.50")).toBe("http://192.168.1.50:10320/v1");
    expect(haUrl(s, "fd00::5")).toBe("http://[fd00::5]:10320/v1");
    expect(haUrl(s, null)).toBeNull();
    expect(haUrl({ ...s, bind: "127.0.0.1", url_hint: "http://127.0.0.1:10320/v1" }, "192.168.1.50")).toBeNull();
    expect(haUrl({ ...s, bind: "192.168.1.50", url_hint: "http://192.168.1.50:10320/v1", published: false }, null)).toBeNull();
    expect(proxyLocalOnly({ bind: "192.168.1.50", published: true, warnings: ["not_published"] })).toBe(true);
  });

  it("a 0.0.0.0 bind never shows 0.0.0.0 as the URL in the card", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state({ bind: "0.0.0.0", url_hint: "http://0.0.0.0:10320/v1" })) });
    render(<LmProxyCard hostForHa="192.168.1.50" />);
    expect(await screen.findByText("http://192.168.1.50:10320/v1")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("0.0.0.0");
  });
});
