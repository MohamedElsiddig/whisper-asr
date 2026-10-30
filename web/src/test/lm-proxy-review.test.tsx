/**
 * #64 review fixes (code-reviewer W1–W6, QA B0–B6, suggestions S2–S5, #64q (5)) for the LM Studio proxy card.
 * Every request is a fake: no backend, no LM Studio, no provider, no paid call. [sample] data only
 * (laptop 192.168.1.50, Home Assistant 192.168.1.60).
 */
import { readFileSync } from "node:fs";
import { createRef } from "react";
import { resolve } from "node:path";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { ProxyState, ProxyTest, WyNetwork, WyOverview } from "../api/types";
import { HomeAssistantCard } from "../components/HomeAssistant";
import { LmProxyCard } from "../components/LmProxy";
import { NetworkAccess, type NetControl } from "../components/NetworkAccess";
import { netView } from "../lib/wyoming";
import { reasonStrip } from "../lib/lmproxy";

const KEY = "lmp_Q7dK2xV9pLm4Rt8Nc1Wz5Hs0Jy3Ab6UeFgTi4Ro3f9a"; // [sample]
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
const okTest = (o: Partial<ProxyTest> = {}): ProxyTest => ({ listening: true, upstream_ok: true, models: ["qwen3.8-4b"], auth: null, latency_ms: 40, error: null, ...o });
const overview = (o: Partial<WyOverview> = {}): WyOverview => ({
  bind: "127.0.0.1", ports: { from: 10310, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [],
  limits: { max_listeners: 8 }, reserved_ports: [1234, 9000, 9001, 10320, 10400], presets: [], listeners: [], ...o,
});
const network = (o: Partial<WyNetwork> = {}): WyNetwork => ({
  state: "local", bind: "127.0.0.1", ports: { from: 10310, to: 10319 }, published: true, platform: "linux", peer_visible: true,
  helper: { online: true }, addresses: [{ address: "192.168.1.50", iface: "wlan0", kind: "wifi", usable: true, reason: null, recommended: true }],
  default_ports: { from: 10310, to: 10319 }, reserved_ports: [], warnings: [], jobs_running: 0, action: null, pending: null, last_applied: null, fallback: null, ...o,
});

type Handler = (body: any) => Response | Promise<Response>;
const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
let calls: { method: string; url: string; body: any }[] = [];
function mockApi(routes: Record<string, Handler>) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input).split("?")[0];
      const method = (init?.method ?? "GET").toUpperCase();
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ method, url, body });
      const h = routes[`${method} ${url}`];
      if (!h) return json({ error: "not found", detail: "not found" }, 404);
      return h(body);
    }),
  );
}
const writes = () => calls.filter((c) => c.method !== "GET").map(({ method, url, body }) => ({ method, url, body }));
const gets = (u = "/api/lm-proxy") => calls.filter((c) => c.method === "GET" && c.url === u);
function deferred<T>() {
  let resolve!: (v: T) => void;
  const p = new Promise<T>((r) => (resolve = r));
  return { p, resolve };
}
const sw = () => screen.getByRole("checkbox", { name: "Conversation proxy on" });

beforeEach(() => {
  act(() => setStateForTests({ workers: [] }));
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("W1 · the shown-once key", () => {
  const firstOn = () => {
    let s = state({ enabled: false, state: "off", key: { set: false, hint: null, created_at: null } });
    mockApi({
      "GET /api/lm-proxy": () => json(s),
      "PATCH /api/lm-proxy": (b) => {
        if (b.enabled === false) return json({ error: "database is locked", detail: "database is locked" }, 500);
        s = state();
        return json({ ...s, key: KEY });
      },
    });
  };

  it("'Done — I've copied it' masks the key and puts focus on Rotate key", async () => {
    firstOn();
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Conversation proxy on" }));
    expect(await screen.findByText(KEY)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Done — I've copied it" }));
    expect(document.body.textContent).not.toContain(KEY);
    expect(screen.getByText("lmp_••••3f9a")).toBeInTheDocument();
    expect(screen.getByText("the key you saved (ends 3f9a)")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Rotate key" })).toHaveFocus());
  });

  it("leaving the Connections tab (active → false) drops the key; coming back shows it masked", async () => {
    firstOn();
    const { rerender } = render(<LmProxyCard active />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Conversation proxy on" }));
    expect(await screen.findByText(KEY)).toBeInTheDocument();
    rerender(<LmProxyCard active={false} />);
    expect(document.body.textContent).not.toContain(KEY);
    rerender(<LmProxyCard active />);
    expect(await screen.findByText("lmp_••••3f9a")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(KEY);
  });

  it("a switch-off that fails keeps the key on screen (it is only dropped once the PATCH succeeds)", async () => {
    firstOn();
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Conversation proxy on" }));
    expect(await screen.findByText(KEY)).toBeInTheDocument();
    fireEvent.click(sw());
    expect(await screen.findByText("database is locked")).toBeInTheDocument();
    await waitFor(() => expect(sw()).toBeChecked());
    expect(screen.getByText(KEY)).toBeInTheDocument();
  });
});

describe("W2 · overlapping writes", () => {
  it("each control is disabled only while its own write runs; an older write's late answer never undoes a newer one", async () => {
    const mcp = deferred<Response>();
    const ld = deferred<Response>();
    let s = state();
    mockApi({
      "GET /api/lm-proxy": () => json(s),
      "PATCH /api/lm-proxy": (b) => ("allow_mcp" in b ? mcp.p : ld.p),
    });
    render(<LmProxyCard />);
    const mcpBox = await screen.findByRole("checkbox", { name: "MCP servers" });
    fireEvent.click(mcpBox);
    expect(screen.getByRole("checkbox", { name: "MCP servers" })).toBeDisabled();
    const loadBox = screen.getByRole("checkbox", { name: "Load and unload" });
    expect(loadBox).toBeEnabled();
    expect(sw()).toBeEnabled();
    fireEvent.click(loadBox);
    expect(screen.getByRole("checkbox", { name: "Load and unload" })).toBeDisabled();
    // the newer write (Load) answers first, with both changes
    s = state({ allow_mcp: true, allow_load: true });
    await act(async () => { ld.resolve(json(s)); });
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "Load and unload" })).toBeEnabled());
    const before = gets().length;
    // the older write (MCP) answers late with the state from before Load was saved: dropped, then one read reconciles
    await act(async () => { mcp.resolve(json(state({ allow_mcp: true, allow_load: false }))); });
    await waitFor(() => expect(gets().length).toBe(before + 1));
    expect(screen.getByRole("checkbox", { name: "Load and unload" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "MCP servers" })).toBeChecked();
  });

  it("a poll answer that lands while a write is in flight is dropped", async () => {
    vi.useFakeTimers();
    let slow: ReturnType<typeof deferred<Response>> | null = null;
    const d = deferred<Response>();
    mockApi({
      "GET /api/lm-proxy": () => (slow ? slow.p : json(state())),
      "PATCH /api/lm-proxy": () => d.p,
    });
    render(<LmProxyCard active />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    slow = deferred<Response>();
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); }); // a poll starts and hangs
    await act(async () => { fireEvent.click(screen.getByRole("checkbox", { name: "MCP servers" })); await vi.advanceTimersByTimeAsync(0); });
    await act(async () => { slow!.resolve(json(state({ allow_mcp: false }))); await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByRole("checkbox", { name: "MCP servers" })).toBeChecked();
    slow = null;
    await act(async () => { d.resolve(json(state({ allow_mcp: true }))); await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByRole("checkbox", { name: "MCP servers" })).toBeChecked();
  });
});

describe("W3 · a Test result from before an off/on is dropped", () => {
  it("Test running, switch off and on again: the old answer never shows", async () => {
    const t = deferred<Response>();
    let s = state();
    mockApi({
      "GET /api/lm-proxy": () => json(s),
      "PATCH /api/lm-proxy": (b) => ((s = state({ enabled: b.enabled, state: b.enabled ? "listening" : "off" })), json(s)),
      "POST /api/lm-proxy/test": () => t.p,
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    fireEvent.click(sw());
    await waitFor(() => expect(sw()).not.toBeChecked());
    await waitFor(() => expect(sw()).toBeEnabled());
    fireEvent.click(sw());
    await screen.findByText("Listening · :10320");
    await act(async () => { t.resolve(json(okTest({ upstream_ok: false, models: [], error: "LM Studio did not answer." }))); });
    expect(screen.queryByText("Test failed")).toBeNull();
    expect(screen.getByRole("button", { name: "Test" })).toBeEnabled();
  });
});

describe("W4 · Limit to Home Assistant", () => {
  it("starts from Home Assistant's entries only (ranges included), drops the rest; Save sends exactly that", async () => {
    mockApi({
      "GET /api/lm-proxy": () => json(state({ allow: ["192.168.1.0/24"], allow_any: true, warnings: ["lan_open"] })),
      "PATCH /api/lm-proxy": (b) => json(state({ ...b })),
    });
    render(<LmProxyCard haAddrs={["192.168.1.60", "10.0.0.0/24"]} />);
    fireEvent.click(await screen.findByRole("button", { name: "Limit to Home Assistant" }));
    expect(screen.getByRole("checkbox", { name: "Allow any address on my network" })).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Remove 192.168.1.60" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove 10.0.0.0/24" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove 192.168.1.0/24" })).toBeNull();
    expect(screen.queryByText(/with none, the proxy stops listening/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes()).toEqual([{ method: "PATCH", url: "/api/lm-proxy", body: { allow: ["192.168.1.60", "10.0.0.0/24"], allow_any: false } }]));
    // the same set the Allowed row calls "Home Assistant only"
    expect(await screen.findByText("Home Assistant only")).toBeInTheDocument();
  });

  it("with no Home Assistant address the editor says what happens with none", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state({ allow: ["192.168.1.0/24"], allow_any: true, warnings: ["lan_open"] })) });
    render(<LmProxyCard haAddrs={[]} />);
    fireEvent.click(await screen.findByRole("button", { name: "Limit to Home Assistant" }));
    expect(screen.queryByRole("button", { name: /^Remove / })).toBeNull();
    expect(screen.getByText("Add Home Assistant's address — with none, the proxy stops listening.")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Add an address" }), { target: { value: "192.168.1.60" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(screen.queryByText(/with none, the proxy stops listening/)).toBeNull();
  });
});

describe("Rotate confirm · Escape stays inside the card", () => {
  it("Escape closes the confirm and does not reach a parent handler", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state()) });
    const parent = vi.fn();
    render(<div onKeyDown={(e) => e.key === "Escape" && parent()}><LmProxyCard /></div>);
    fireEvent.click(await screen.findByRole("button", { name: "Rotate key" }));
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(parent).not.toHaveBeenCalled();
  });
});

describe("Network access opened from the proxy card", () => {
  it("opens the panel and moves focus to its first enabled control", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/wyoming/network": () => json(network()),
      "GET /api/lm-proxy": () => json(state({ bind: "127.0.0.1", url_hint: "http://127.0.0.1:10320/v1" })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
    });
    const { container } = render(<HomeAssistantCard />);
    await screen.findByText("Listening · :10320");
    const proxy = container.querySelector<HTMLElement>("#ha-proxy")!;
    const b = await within(proxy).findByRole("button", { name: "Let Home Assistant reach this machine…" });
    await waitFor(() => expect(b).toBeEnabled());
    fireEvent.click(b);
    await waitFor(() => expect(document.activeElement?.closest(".ha-np")).not.toBeNull());
    const first = container.querySelector(".ha-np")!.querySelector("input:not(:disabled), select:not(:disabled), button:not(:disabled)");
    expect(document.activeElement).toBe(first);
  });

  it("an unmounted Network access clears the control it handed out", () => {
    const control = createRef<NetControl | null>() as { current: NetControl | null };
    const { unmount } = render(<NetworkAccess view={netView(overview(), network(), true)} net={network()} mac={false} onPanel={() => undefined} onChanged={() => undefined} control={control} />);
    expect(control.current).not.toBeNull();
    unmount();
    expect(control.current).toBeNull();
  });
});

describe("W5 / B1 · the editor's Allow any asks first", () => {
  it("Cancel leaves it off and puts focus back on the box; Allow ticks it, and Save sends allow_any: true", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state()), "PATCH /api/lm-proxy": (b) => json(state({ ...b })) });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const box = screen.getByRole("checkbox", { name: "Allow any address on my network" });
    expect(box).toHaveAccessibleDescription("Only on a network you trust.");
    fireEvent.click(box);
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent("Only on a network you trust.");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.keyDown(dlg, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(box).not.toBeChecked();
    await waitFor(() => expect(box).toHaveFocus());
    fireEvent.click(box);
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Allow any address" }));
    expect(screen.getByRole("checkbox", { name: "Allow any address on my network" })).toBeChecked();
    expect(writes()).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes()).toEqual([{ method: "PATCH", url: "/api/lm-proxy", body: { allow: ["192.168.1.60"], allow_any: true } }]));
  });

  it("the strip's confirm says the same 'only on a network you trust'", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state({ state: "error", reason: "needs_allowlist", allow: [] })) });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Allow any address…" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("Only on a network you trust.");
  });
});

describe("W6 · the proxy card doesn't wait for Wyoming", () => {
  it("/api/wyoming fails: the proxy card still renders and works; its Network button says why it is off", async () => {
    mockApi({
      "GET /api/wyoming": () => json({ error: "boom", detail: "boom" }, 500),
      "GET /api/lm-proxy": () => json(state({ bind: "127.0.0.1", url_hint: "http://127.0.0.1:10320/v1" })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByText("Couldn't read the listeners.")).toBeInTheDocument();
    expect(await screen.findByText("Listening · :10320")).toBeInTheDocument();
    const b = screen.getByRole("button", { name: "Let Home Assistant reach this machine…" });
    expect(b).toBeDisabled();
    expect(b).toHaveAccessibleDescription(/Network access couldn't be read/);
    expect(screen.getByText("The address shows once Network access loads.")).toBeInTheDocument();
    expect(screen.queryByText(/Turn on Network access first/)).toBeNull();
  });

  it("/api/wyoming still loading: the proxy card shows; when Wyoming arrives the card is not read again (not remounted)", async () => {
    const wy = deferred<Response>();
    mockApi({
      "GET /api/wyoming": () => wy.p,
      "GET /api/lm-proxy": () => json(state()),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
    });
    render(<HomeAssistantCard />);
    expect(screen.getByText("Loading Home Assistant listeners…")).toBeInTheDocument();
    expect(await screen.findByText("Listening · :10320")).toBeInTheDocument();
    const n = gets().length;
    await act(async () => { wy.resolve(json(overview())); });
    await screen.findByText("Home Assistant (Wyoming)");
    await waitFor(() => expect(screen.queryByText("Loading Home Assistant listeners…")).toBeNull());
    expect(gets().length).toBe(n);
  });
});

describe("B0 · the proxy's three switches take a click on their track", () => {
  it("each is an .sw2 input followed by its <i> track, and the track lets clicks through (ce61774)", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state()) });
    render(<LmProxyCard />);
    await screen.findByText("Listening · :10320");
    for (const name of ["Conversation proxy on", "Load and unload", "MCP servers"]) {
      const input = screen.getByRole("checkbox", { name });
      expect(input.parentElement).toHaveClass("sw2");
      expect(input.nextElementSibling?.tagName).toBe("I");
    }
    const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
    expect(css).toMatch(/\.sw2 i \{[^}]*pointer-events: none/);
    // nothing in the proxy block turns the track back into a click target
    const lmp = css.slice(css.indexOf("renamed lmp-"));
    expect(lmp).not.toMatch(/sw2[^{]*\{[^}]*pointer-events/);
  });
});

describe("B2 · Save with a typed address", () => {
  it("an invalid typed address blocks Save with words, nothing is written", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state()), "PATCH /api/lm-proxy": (b) => json(state({ ...b })) });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Add an address" }), { target: { value: "ha.local" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Use an IP address or a range (CIDR)");
    expect(screen.getByRole("textbox", { name: "Add an address" })).toHaveFocus();
    expect(writes()).toEqual([]);
  });
});

describe("B4 · the strip's confirm stays open when Allow any fails", () => {
  it("422 → the words show, the confirm is still open", async () => {
    mockApi({
      "GET /api/lm-proxy": () => json(state({ state: "error", reason: "needs_allowlist", allow: [] })),
      "PATCH /api/lm-proxy": () => json({ error: "x", detail: "x", code: "bad_allow", field: "allow" }, 422),
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Allow any address…" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Allow any address" }));
    expect(await screen.findByText("Use IP addresses or ranges (CIDR), at most 32.")).toBeInTheDocument();
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
  });
});

describe("suggestions", () => {
  it("S2: a neutral 'Starting…' pill while the switch-on is saved", async () => {
    const d = deferred<Response>();
    mockApi({ "GET /api/lm-proxy": () => json(state({ enabled: false, state: "off" })), "PATCH /api/lm-proxy": () => d.p });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Conversation proxy on" }));
    const pill = screen.getByText("Starting…");
    expect(pill).toHaveClass("neutral");
    expect(screen.queryByText("Not listening")).toBeNull();
    await act(async () => { d.resolve(json(state())); });
    expect(await screen.findByText("Listening · :10320")).toBeInTheDocument();
  });

  it("S3: a rotate that worked is not reported as failed when the follow-up read fails", async () => {
    let fail = false;
    mockApi({
      "GET /api/lm-proxy": () => (fail ? json({ error: "boom", detail: "boom" }, 500) : json(state())),
      "POST /api/lm-proxy/key": () => ((fail = true), json({ key: KEY2, key_hint: "2c4x".slice(-4), created_at: "2026-10-30T15:00:00" })),
    });
    render(<LmProxyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Rotate key" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Make a new key" }));
    expect(await screen.findByText(KEY2)).toBeInTheDocument();
    expect(screen.queryByText("boom")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("S4: the Network buttons call the callback; with a reason they are disabled and say why", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state({ state: "error", reason: "port_reserved" })) });
    const onNetwork = vi.fn();
    const { rerender } = render(<LmProxyCard onNetwork={onNetwork} />);
    fireEvent.click(await screen.findByRole("button", { name: "Change…" }));
    expect(onNetwork).toHaveBeenCalledOnce();
    rerender(<LmProxyCard onNetwork={onNetwork} networkWhy="Start the host helper first (System → Machines & models → This machine)." />);
    const b = screen.getByRole("button", { name: "Change…" });
    expect(b).toBeDisabled();
    expect(b).toHaveAccessibleDescription(/Start the host helper first/);
  });

  it("S5: bind_failed on 0.0.0.0 / :: says 'on every address'", () => {
    expect(reasonStrip("bind_failed", { port: 10320, host: "0.0.0.0" }).b).toBe("Not listening: port 10320 couldn't be opened on every address.");
    expect(reasonStrip("bind_failed", { port: 10320, host: "::" }).b).toBe("Not listening: port 10320 couldn't be opened on every address.");
    expect(reasonStrip("bind_failed", { port: 10320, host: "192.168.1.50" }).b).toBe("Not listening: port 10320 couldn't be opened on 192.168.1.50.");
  });

  it("#64q (5): no Mac note under Allowed (Network access already says it)", async () => {
    mockApi({ "GET /api/lm-proxy": () => json(state({ warnings: ["mac_peer_hidden"] })) });
    render(<LmProxyCard />);
    await screen.findByText("Listening · :10320");
    expect(screen.queryByText(/This Mac can't see who is connecting/)).toBeNull();
  });
});
