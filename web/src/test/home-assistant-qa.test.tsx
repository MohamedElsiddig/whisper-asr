/**
 * MU56 independent QA (qa-engineer, 2026-10-30): the paths home-assistant.test.tsx does not cover — network access
 * progress → done / rollback / reconnecting / pending / helper offline / Turn off while a job runs, listener CRUD
 * edges (PATCH diff, remove, allow-any confirm, 422 without a code, too_many_listeners, row errors), Test errors,
 * Last requests privacy, the proxy card making no request, and the Voices group's cancel / race / 404.
 * Every request is a fake (no backend, no provider, no paid call).
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { VoiceModelRow, WyListener, WyNetwork, WyOverview } from "../api/types";
import { HomeAssistantCard, ProxyCard } from "../components/HomeAssistant";
import { VoiceModelsGroup } from "../components/VoiceModels";
import { netErrorText, serverFieldError } from "../lib/wyoming";
import { ApiError } from "../api/client";

const overview = (o: Partial<WyOverview> = {}): WyOverview => ({
  bind: "127.0.0.1",
  ports: { from: 10310, to: 10319 },
  published: true,
  peer_visible: true,
  platform: "linux",
  warnings: [],
  limits: { max_listeners: 8 },
  reserved_ports: [1234, 9000, 9001, 10200, 10201, 10320, 10400],
  presets: [],
  listeners: [],
  ...o,
});
const listener = (o: Partial<WyListener> = {}): WyListener => ({
  id: "l1", type: "stt", name: "Assist EN", enabled: true, port: 10310, language: "en", engine: "whisper", model: "turbo",
  worker_id: null, fallback_model: null, voice: null, allow: ["192.168.1.60"], allow_any: false, keep_in_history: false,
  vocabulary: true, state: "listening", reason: null, recent: [], engine_state: null, denied: 0, last_denied: null, ...o,
});
const speak = (o: Partial<WyListener> = {}) =>
  listener({ id: "t1", type: "tts", name: "Speak EN", port: 10314, engine: "paradee", model: "paradee-8m-v1.2", voice: "af_heart", vocabulary: false, engine_state: { ready: true, reason: null }, ...o });

const ADDR: WyNetwork["addresses"] = [
  { address: "192.168.1.50", iface: "wlan0", kind: "wifi", usable: true, reason: null, recommended: true },
  { address: "192.168.1.70", iface: "enp3s0", kind: "ethernet", usable: true, reason: null, recommended: false },
];
const network = (o: Partial<WyNetwork> = {}): WyNetwork => ({
  state: "local", bind: "127.0.0.1", ports: { from: 10310, to: 10319 }, published: true, platform: "linux", peer_visible: true,
  helper: { online: true }, addresses: ADDR, default_ports: { from: 10310, to: 10319 }, reserved_ports: [], warnings: [],
  jobs_running: 0, action: null, pending: null, last_applied: null, fallback: null, ...o,
});
const steps = (save: string, restart: string, check: string) => [
  { key: "save", label: "Saving settings", status: save },
  { key: "restart", label: "Restarting the app", status: restart },
  { key: "check", label: "Checking the ports", status: check },
];
const action = (status: string, o: Partial<NonNullable<WyNetwork["action"]>> = {}): NonNullable<WyNetwork["action"]> => ({
  id: "a1", action: "wyoming_network", status, steps: steps("done", status === "running" ? "running" : "done", "pending"), error: null, code: null,
  params: { mode: "lan", bind: "192.168.1.50", ports: { from: 10310, to: 10319 } }, ...o,
});

const PARADEE: VoiceModelRow = {
  id: "paradee-8m-v1.2", engine: "paradee", label: "Paradee", languages: ["en"], runs_on: "cpu", host: "app", size_bytes: 8463946, vram_mb: 0,
  licence: "Apache-2.0", licence_url: null, repo: "sahilmahendrakar/Paradee-8M-v1.2", revision: "ed2934d4df8a4fd891e29584c5e1104649409765",
  voices: [{ name: "af_heart", label: "American English — female", languages: ["en"], default: true }],
  state: "present", reason: null, download: null, used_by: [], engine_state: { ready: true, reason: null },
};

type Handler = (body: any, url: string) => Response | Promise<Response>;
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
      const h = routes[`${method} ${url.split("?")[0]}`] ?? routes[`${method} ${url}`];
      if (!h) return json({ error: "not found", detail: "not found" }, 404);
      return h(body, url);
    }),
  );
}
const noVoices = () => json({ models: [], sample: { en: "", ar: "" } });
const writes = () => calls.filter((c) => c.method !== "GET");

beforeEach(() => {
  act(() => setStateForTests({ workers: [] }));
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("QA · 56b network access — progress, rollback, pending", () => {
  it("apply → live steps → done: the poll turns the progress into 'Home Assistant can reach …'", async () => {
    let n = network();
    let polls = 0;
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": noVoices,
      "GET /api/wyoming/network": () => {
        if (n.state === "applying" && ++polls >= 2) n = network({ state: "lan", bind: "192.168.1.50", action: action("done"), last_applied: { id: "a1", bind: "192.168.1.50", ports: { from: 10310, to: 10319 }, at: "2026-10-30T10:15:00Z" } });
        return json(n);
      },
      "POST /api/wyoming/network": () => {
        n = network({ state: "applying", action: action("running") });
        return json({ id: "a1", network: n }, 202);
      },
    });
    render(<HomeAssistantCard />);
    const open = await screen.findByRole("button", { name: "Let Home Assistant reach this machine…" });
    await waitFor(() => expect(open).toBeEnabled());
    fireEvent.click(open);
    fireEvent.click(screen.getByRole("button", { name: "Apply — restarts the app (about 10 s)" }));
    expect(await screen.findByRole("region", { name: "Opening ports" })).toBeInTheDocument();
    expect(await screen.findByText(/Home Assistant can reach 192\.168\.1\.50:10310–10319/, undefined, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Opening ports" })).toBeNull();
  }, 10000);

  it("the app restarting (GET fails) shows Reconnecting…, then the rollback code's own words", async () => {
    let phase = 0;
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": noVoices,
      "GET /api/wyoming/network": () => {
        if (phase === 0) return json(network());
        if (phase === 1) {
          phase = 2;
          throw new TypeError("Failed to fetch");
        }
        return json(network({ state: "local", action: action("failed", { code: "rolled_back", error: "The app didn't answer on :9000 — the previous settings were restored." }) }));
      },
      "POST /api/wyoming/network": () => {
        phase = 1;
        return json({ id: "a1", network: network({ state: "applying", action: action("running") }) }, 202);
      },
    });
    render(<HomeAssistantCard />);
    const open = await screen.findByRole("button", { name: "Let Home Assistant reach this machine…" });
    await waitFor(() => expect(open).toBeEnabled());
    fireEvent.click(open);
    fireEvent.click(screen.getByRole("button", { name: "Apply — restarts the app (about 10 s)" }));
    expect(await screen.findByText("Reconnecting…", undefined, { timeout: 3000 })).toBeInTheDocument();
    const alert = await screen.findByText(/the previous settings were restored/, undefined, { timeout: 5000 });
    expect(alert.closest("[role=alert]")).toHaveTextContent("Couldn't change network access.");
  }, 10000);

  it("rollback codes without a message fall back to the card's sentences", () => {
    expect(netErrorText("rolled_back", null, "")).toMatch(/previous settings were restored/);
    expect(netErrorText("rollback_failed", null, "")).toMatch(/run make up/);
    expect(netErrorText("ports_reserved", { reserved: [10320] }, "")).toBe("The range includes 10320. Pick another range.");
    expect(netErrorText("helper_offline", null, "x")).toMatch(/host helper isn't running/);
  });

  it("a page opened mid-apply picks the live progress up again", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": noVoices,
      "GET /api/wyoming/network": () => json(network({ state: "applying", action: action("running") })),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByRole("region", { name: "Opening ports" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Add listener" })).toBeDisabled());
  });

  it("a stored wait-and-apply shows the pending strip; Don't wait sends DELETE …/pending", async () => {
    let pending: WyNetwork["pending"] = { mode: "lan", bind: "192.168.1.50", ports: { from: 10310, to: 10319 }, since: "2026-10-30T10:00:00Z" };
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": noVoices,
      "GET /api/wyoming/network": () => json(network({ state: pending ? "pending" : "local", pending })),
      "DELETE /api/wyoming/network/pending": () => {
        pending = null;
        return new Response(null, { status: 204 });
      },
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByText("Waiting for the transcription to finish.")).toBeInTheDocument();
    expect(screen.getByText(/opens 192\.168\.1\.50:10310–10319/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Don't wait" }));
    await waitFor(() => expect(writes()).toEqual([expect.objectContaining({ method: "DELETE", url: "/api/wyoming/network/pending" })]));
    await waitFor(() => expect(screen.queryByText("Waiting for the transcription to finish.")).toBeNull());
  });

  it("helper offline: the button is disabled with the way out; restart_needed says so", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": noVoices,
      "GET /api/wyoming/network": () => json(network({ state: "restart_needed", helper: { online: false } })),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByText("Start the host helper first (System → Machines & models → This machine).")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Let Home Assistant reach this machine…" })).toBeDisabled();
    expect(screen.getByText("Saved network settings aren't live yet.")).toBeInTheDocument();
  });

  it("client-side port check: a span over 100 or a reversed range never posts", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview()), "GET /api/tts/models": noVoices, "GET /api/wyoming/network": () => json(network()) });
    render(<HomeAssistantCard />);
    const open = await screen.findByRole("button", { name: "Let Home Assistant reach this machine…" });
    await waitFor(() => expect(open).toBeEnabled());
    fireEvent.click(open);
    fireEvent.change(screen.getByRole("textbox", { name: "Last port" }), { target: { value: "10500" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply — restarts the app (about 10 s)" }));
    expect(await screen.findByText("Use at most 100 ports.")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Last port" }), { target: { value: "10300" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply — restarts the app (about 10 s)" }));
    expect(await screen.findByText(/the lower one first/)).toBeInTheDocument();
    expect(writes()).toEqual([]);
  });

  it("a 409 listeners_outside_range from the panel stays in the panel with its sentence", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": noVoices,
      "GET /api/wyoming/network": () => json(network()),
      "POST /api/wyoming/network": () => json({ error: "outside", detail: "outside", code: "listeners_outside_range", ids: ["l1"] }, 409),
    });
    render(<HomeAssistantCard />);
    const open = await screen.findByRole("button", { name: "Let Home Assistant reach this machine…" });
    await waitFor(() => expect(open).toBeEnabled());
    fireEvent.click(open);
    fireEvent.click(screen.getByRole("button", { name: "Apply — restarts the app (about 10 s)" }));
    expect(await screen.findByText(/Some listeners use ports outside the new range/)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Which address should Home Assistant use?" })).toBeInTheDocument();
  });

  // BUG (QA-1): Turn off refused while a job runs → the busy panel's "Wait and apply automatically" re-applies LAN.
  it("Turn off while a transcription runs: Wait and apply automatically sends {mode: local, wait: true}", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ bind: "192.168.1.50" })),
      "GET /api/tts/models": noVoices,
      "GET /api/wyoming/network": () => json(network({ state: "lan", bind: "192.168.1.50" })),
      "POST /api/wyoming/network": (b) =>
        b.wait
          ? json({ pending: true, network: network({ state: "pending", bind: "192.168.1.50", pending: { mode: "local", bind: "127.0.0.1", ports: { from: 10310, to: 10319 }, since: "x" } }) }, 202)
          : json({ error: "jobs running", detail: "jobs running", code: "jobs_running", count: 1 }, 409),
    });
    render(<HomeAssistantCard />);
    const off = await screen.findByRole("button", { name: "Turn off" });
    await waitFor(() => expect(off).toBeEnabled());
    fireEvent.click(off);
    fireEvent.click(await screen.findByRole("button", { name: "Wait and apply automatically" }));
    await waitFor(() => expect(writes().length).toBe(2));
    expect(writes()[1].body).toEqual({ mode: "local", wait: true });
  });
});

describe("QA · listeners CRUD against the API shapes", () => {
  it("Edit sends only the changed field (PATCH diff); Cancel sends nothing", async () => {
    const l = listener();
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [l] })),
      "GET /api/tts/models": noVoices,
      "PATCH /api/wyoming/listeners/l1": (b) => json({ ...l, ...b }),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist EN" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(writes()).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Edit Assist EN" }));
    const form = screen.getByRole("form", { name: "Edit listener" });
    fireEvent.change(within(form).getByRole("textbox", { name: /^Port/ }), { target: { value: "10311" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0]).toMatchObject({ method: "PATCH", url: "/api/wyoming/listeners/l1", body: { port: 10311 } });
  });

  it("Edit with nothing changed saves without a request", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [listener(), speak()] })), "GET /api/tts/models": noVoices });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Speak EN" }));
    fireEvent.click(within(screen.getByRole("form", { name: "Edit listener" })).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("form", { name: "Edit listener" })).toBeNull());
    expect(writes()).toEqual([]);
  });

  it("Remove listener asks first (Cancel focused), then DELETEs and the row goes", async () => {
    let ls = [listener()];
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: ls })),
      "GET /api/tts/models": noVoices,
      "DELETE /api/wyoming/listeners/l1": () => {
        ls = [];
        return new Response(null, { status: 204 });
      },
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist EN" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove listener" }));
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent("Remove Assist EN? Home Assistant loses port 10310");
    expect(within(dlg).getByRole("button", { name: "Cancel" })).toHaveFocus();
    expect(writes()).toEqual([]);
    fireEvent.click(within(dlg).getByRole("button", { name: "Remove listener" }));
    await waitFor(() => expect(writes()).toEqual([expect.objectContaining({ method: "DELETE", url: "/api/wyoming/listeners/l1" })]));
    expect(await screen.findByText("No listeners yet")).toBeInTheDocument();
  });

  it("Allow any: Cancel sends nothing; confirming PATCHes allow_any: true", async () => {
    const l = listener({ state: "error", reason: "needs_allowlist", allow: [], last_denied: null });
    mockApi({
      "GET /api/wyoming": () => json(overview({ bind: "192.168.1.50", listeners: [l] })),
      "GET /api/tts/models": noVoices,
      "PATCH /api/wyoming/listeners/l1": (b) => json({ ...l, ...b, state: "listening", reason: null }),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByRole("button", { name: "Add an address…" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Allow any address…" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Allow any address…" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Allow any address" }));
    await waitFor(() => expect(writes()).toEqual([expect.objectContaining({ method: "PATCH", body: { allow_any: true } })]));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });

  it("a 422 from request validation (no code) and too_many_listeners land in the form bar", async () => {
    let n = 0;
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": noVoices,
      "POST /api/wyoming/listeners": () =>
        ++n === 1
          ? json({ error: "Request validation failed", detail: "Request validation failed" }, 422)
          : json({ error: "too many", detail: "too many", code: "too_many_listeners" }, 422),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add listener" }));
    const form = screen.getByRole("form", { name: "New listener" });
    fireEvent.change(within(form).getByRole("textbox", { name: /^Name/ }), { target: { value: "Kitchen" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    expect(await within(form).findByText("Request validation failed")).toBeInTheDocument();
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    expect(await within(form).findByText("That's the most listeners this app runs. Remove one first.")).toBeInTheDocument();
    expect(writes()[0].body).toMatchObject({ type: "stt", name: "Kitchen", port: 10310, language: "en", engine: "whisper", model: "turbo", allow: [], allow_any: false, vocabulary: true, keep_in_history: false });
  });

  it("port_taken / bad_allow from the server land on their field", () => {
    const e1 = new ApiError(422, "taken", "taken", { code: "port_taken", field: "port" });
    expect(serverFieldError(e1, { range: { from: 10310, to: 10319 }, port: 10312, listeners: [{ id: "l2", name: "Assist AR", port: 10312 }] })).toEqual({ field: "port", text: "Port 10312 is used by Assist AR." });
    const e2 = new ApiError(422, "bad", "bad", { code: "bad_allow", field: "allow" });
    expect(serverFieldError(e2, { range: { from: 10310, to: 10319 }, listeners: [] }).field).toBe("allow");
  });

  it("Add listener is disabled at the listener limit, with the reason", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview({ limits: { max_listeners: 1 }, listeners: [listener()] })), "GET /api/tts/models": noVoices });
    render(<HomeAssistantCard />);
    const add = await screen.findByRole("button", { name: "Add listener" });
    expect(add).toBeDisabled();
    expect(add).toHaveAttribute("title", "That's the most listeners this app runs.");
  });

  it("a failed start shows the server's sentence on that row, and the switch stays as it was", async () => {
    const l = listener({ enabled: false, state: "off" });
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [l] })),
      "GET /api/tts/models": noVoices,
      "POST /api/wyoming/listeners/l1/start": () => json({ error: "Port 10310 is outside the published range.", detail: "x", code: "port_out_of_range", field: "port" }, 422),
    });
    render(<HomeAssistantCard />);
    const sw = await screen.findByRole("checkbox", { name: "Assist EN on" });
    expect(screen.getByRole("button", { name: "Test" })).toBeDisabled();
    fireEvent.click(sw);
    expect(await screen.findByText("Port 10310 is outside the published range.")).toBeInTheDocument();
    expect(sw).not.toBeChecked();
  });

  it("Test refused (409 not_listening) says why in words", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [listener()] })),
      "GET /api/tts/models": noVoices,
      "POST /api/wyoming/listeners/l1/test": () => json({ error: "not listening", detail: "x", code: "not_listening" }, 409),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    expect(await screen.findByText(/The listener isn't on\. Turn it on first\./)).toBeInTheDocument();
    expect(screen.getByText("Test failed")).toBeInTheDocument();
  });

  it("Last requests: speech-to-text shows what was heard; text-to-speech never shows text even if a stray field arrives", async () => {
    const stt = listener({ recent: [{ at: "2026-10-30T10:00:00Z", peer: "192.168.1.60", audio_sec: 2.1, language: "en", engine: "whisper", model: "turbo", worker: null, fallback_from: null, latency_ms: 380, outcome: "ok", chars: 25, heard: "turn on the kitchen light", gpu: null }] });
    const tts = speak({ recent: [{ at: "2026-10-30T10:00:00Z", peer: "192.168.1.60", chars: 31, voice: "af_heart", voice_source: "default", parts: 1, audio_sec: 2.4, gen_ms: 160, first_audio_ms: 120, engine: "paradee", outcome: "ok", heard: "SECRET SPOKEN TEXT", text: "SECRET SPOKEN TEXT" } as any] });
    mockApi({ "GET /api/wyoming": () => json(overview({ bind: "192.168.1.50", listeners: [stt, tts] })), "GET /api/tts/models": noVoices });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Details for Assist EN" }));
    fireEvent.click(screen.getByRole("button", { name: "Details for Speak EN" }));
    expect(screen.getByText("“turn on the kitchen light”")).toBeInTheDocument();
    expect(screen.queryByText(/SECRET SPOKEN TEXT/)).toBeNull();
    expect(screen.getByText("Only the length is kept, never the text. Last 20, in memory only, cleared when the app restarts.")).toBeInTheDocument();
    // Details copy block: Host + Port with Copy buttons
    expect(screen.getAllByRole("button", { name: "Copy host" })).toHaveLength(2);
    expect(screen.getAllByText("192.168.1.50").length).toBeGreaterThanOrEqual(2);
  });
});

describe("QA · proxy card (56n, not deployed)", () => {
  it("is shown as Coming soon, cannot be switched on, and makes no request", () => {
    mockApi({});
    render(<ProxyCard />);
    expect(screen.getByText("Coming soon")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Conversation proxy on (coming soon)" })).toBeDisabled();
    expect(calls).toEqual([]);
  });

  it("the whole card never calls a proxy route", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview()), "GET /api/tts/models": noVoices });
    render(<HomeAssistantCard />);
    expect(await screen.findByText("Conversation proxy (LM Studio)")).toBeInTheDocument();
    expect(calls.map((c) => c.url).filter((u) => /proxy|lm_proxy|lm-proxy|10320/.test(u))).toEqual([]);
    expect(writes()).toEqual([]);
  });
});

describe("QA · 60b Voices group", () => {
  it("downloading shows progress and Cancel posts …/download/cancel; other downloads wait", async () => {
    let row: VoiceModelRow = { ...PARADEE, state: "downloading", download: { status: "running", bytes: 4231973, total: 8463946, error: null, started_at: null, finished_at: null } };
    mockApi({
      "GET /api/tts/models": () => json({ models: [row, { ...PARADEE, id: "other", label: "Other", state: "absent" }], sample: { en: "", ar: "" } }),
      "POST /api/tts/models/paradee-8m-v1.2/download/cancel": () => {
        row = { ...PARADEE, state: "absent", download: null };
        return json(row);
      },
    });
    render(<VoiceModelsGroup />);
    expect(await screen.findByLabelText("Downloading Paradee, 50%")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Download/ })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(writes()).toEqual([expect.objectContaining({ method: "POST", url: "/api/tts/models/paradee-8m-v1.2/download/cancel" })]));
    expect(await screen.findAllByRole("button", { name: "Download · 8.46 MB" })).toHaveLength(2);
  });

  it("removing a model no enabled listener uses sends no force; Escape closes the confirm", async () => {
    mockApi({
      "GET /api/tts/models": () => json({ models: [{ ...PARADEE, used_by: [{ id: "t1", name: "Speak EN", enabled: false }] }], sample: { en: "", ar: "" } }),
      "DELETE /api/tts/models/paradee-8m-v1.2": () => json({ removed: true, stopped: [] }),
    });
    render(<VoiceModelsGroup />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove Paradee from disk" }));
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent("Remove Paradee from disk? Frees 8.46 MB.");
    expect(within(dlg).getByRole("button", { name: "Cancel" })).toHaveFocus();
    fireEvent.keyDown(dlg, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Remove Paradee from disk" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(writes()[0]?.url).toBe("/api/tts/models/paradee-8m-v1.2"));
  });

  it("a listener enabled meanwhile (409 model_in_use) turns the confirm into 'This will stop …', then force=1", async () => {
    mockApi({
      "GET /api/tts/models": () => json({ models: [PARADEE], sample: { en: "", ar: "" } }),
      "DELETE /api/tts/models/paradee-8m-v1.2": (_b, url) =>
        url.includes("force=1") ? json({ removed: true, stopped: [{ id: "t1", name: "Speak EN" }] }) : json({ error: "This will stop Speak EN.", detail: "x", code: "model_in_use", listeners: [{ id: "t1", name: "Speak EN" }] }, 409),
    });
    render(<VoiceModelsGroup />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove Paradee from disk" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Remove" }));
    expect(await screen.findByText("This will stop Speak EN.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Stop and remove" }));
    await waitFor(() => expect(writes().map((c) => c.url)).toEqual(["/api/tts/models/paradee-8m-v1.2", "/api/tts/models/paradee-8m-v1.2?force=1"]));
  });

  it("a refusal (409 loaded) is shown on the row", async () => {
    mockApi({
      "GET /api/tts/models": () => json({ models: [PARADEE], sample: { en: "", ar: "" } }),
      "DELETE /api/tts/models/paradee-8m-v1.2": () => json({ error: "The voice is loaded on the worker.", detail: "x", code: "loaded" }, 409),
    });
    render(<VoiceModelsGroup />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove Paradee from disk" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Remove" }));
    expect(await screen.findByText("The voice is loaded on the worker.")).toBeInTheDocument();
  });

  it("an app without the TTS API (404) shows no Voices group", async () => {
    mockApi({});
    const { container } = render(<VoiceModelsGroup />);
    await waitFor(() => expect(calls.length).toBe(1));
    expect(container).toBeEmptyDOMElement();
  });
});
