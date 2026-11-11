/**
 * MU56 — #56 Home Assistant (Wyoming) + #60 text-to-speech in System → Connections, the 56b network access panel
 * and the 60b Voices group. Every request is a fake (no backend, no provider, no paid call).
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { VoiceModelRow, WyListener, WyNetwork, WyOverview, WyRecentStt } from "../api/types";
import { HomeAssistantCard } from "../components/HomeAssistant";
import { CHANGE_DEBOUNCE_MS } from "../api/changes";
import { emitChange } from "./changeFeed";
import { VoicesCard } from "../components/VoiceModels";
import {
  headerPill,
  isIpOrCidr,
  listenerStatus,
  nameError,
  netErrorText,
  portError,
  portHint,
  stripText,
  sttOutcome,
  ttsOutcome,
  voiceShort,
} from "../lib/wyoming";

const PRESETS: WyOverview["presets"] = [
  { key: "assist_en", type: "stt", name: "Assist EN", port: 10310, language: "en", engine: "whisper", model: "turbo", voice: null, available: true },
  { key: "assist_ar", type: "stt", name: "Assist AR", port: 10312, language: "ar", engine: "whisper", model: "large-v3", voice: null, available: true },
  { key: "speak_en", type: "tts", name: "Speak EN", port: 10314, language: "en", engine: "paradee", model: "paradee-8m-v1.2", voice: "af_heart", available: true },
  { key: "speak_ar", type: "tts", name: "Speak AR", port: 10316, language: "ar", engine: "supertonic", model: "supertonic-3", voice: "ar_female", available: true },
];

const overview = (o: Partial<WyOverview> = {}): WyOverview => ({
  bind: "127.0.0.1",
  ports: { from: 10310, to: 10319 },
  published: true,
  peer_visible: true,
  platform: "linux",
  warnings: [],
  limits: { max_listeners: 8 },
  reserved_ports: [1234, 9000, 9001, 10320, 10400],
  presets: PRESETS,
  listeners: [],
  engines: { tts: { paradee: { available: true, model_present: true, companion_up: true, loaded: true }, supertonic: { available: true, model_present: true, companion_up: true, supported: true, loaded: false } } },
  ...o,
});

const listener = (o: Partial<WyListener> = {}): WyListener => ({
  id: "l1", type: "stt", name: "Assist EN", enabled: true, port: 10310, language: "en", engine: "whisper", model: "turbo",
  worker_id: null, fallback_model: null, voice: null, allow: ["192.168.1.60"], allow_any: false, keep_in_history: false,
  vocabulary: true, state: "listening", reason: null, recent: [], engine_state: null, denied: 0, last_denied: null, ...o,
});
const speak = (o: Partial<WyListener> = {}) =>
  listener({ id: "t1", type: "tts", name: "Speak EN", port: 10314, engine: "paradee", model: "paradee-8m-v1.2", voice: "af_heart", vocabulary: false, engine_state: { ready: true, reason: null }, ...o });

const PARADEE: VoiceModelRow = {
  id: "paradee-8m-v1.2", engine: "paradee", label: "Paradee", languages: ["en"], runs_on: "cpu", host: "app", size_bytes: 8463946, vram_mb: 0,
  licence: "Apache-2.0", licence_url: null, repo: "sahilmahendrakar/Paradee-8M-v1.2", revision: "ed2934d4df8a4fd891e29584c5e1104649409765",
  voices: [
    { name: "af_heart", label: "American English — female", languages: ["en"], default: true },
    { name: "am_puck", label: "American English — male", languages: ["en"], default: false },
    { name: "bm_fable", label: "British English — male", languages: ["en"], default: false },
    { name: "bf_isabella", label: "British English — female", languages: ["en"], default: false },
  ],
  state: "present", reason: null, download: null, used_by: [], engine_state: { ready: true, reason: null },
};
// Supertonic S3: Arabic is Supertonic 3 on the CPU (S5: LFM3-Audio is retired). Here: not available on this machine.
const SUPERTONIC: VoiceModelRow = {
  ...PARADEE, id: "supertonic-3", engine: "supertonic", label: "Supertonic 3", languages: ["ar"], size_bytes: 401215488,
  licence: "OpenRAIL-M", repo: "Supertone/supertonic-3", revision: "724fb5ab00000000000000000000000000000000",
  voices: [{ name: "ar_female", label: "Arabic — female", languages: ["ar"], default: true }],
  state: "unavailable", reason: "not_supported", engine_state: { ready: false, reason: "not_supported" },
};

const network = (o: Partial<WyNetwork> = {}): WyNetwork => ({
  state: "local", bind: "127.0.0.1", ports: { from: 10310, to: 10319 }, published: true, platform: "linux", peer_visible: true,
  helper: { online: true },
  addresses: [
    { address: "192.168.1.50", iface: "wlan0", kind: "wifi", usable: true, reason: null, recommended: true },
    { address: "192.168.1.70", iface: "enp3s0", kind: "ethernet", usable: true, reason: null, recommended: false },
    { address: "172.17.0.1", iface: "docker0", kind: "docker", usable: false, reason: "docker", recommended: false },
    { address: "100.64.0.10", iface: "tun0", kind: "vpn", usable: false, reason: "vpn", recommended: false },
  ],
  default_ports: { from: 10310, to: 10319 }, reserved_ports: [], warnings: [], jobs_running: 0, action: null, pending: null, last_applied: null, fallback: null,
  ...o,
});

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
      const key = `${method} ${url.split("?")[0]}`;
      const h = routes[key] ?? routes[`${method} ${url}`];
      if (!h) return json({ error: "not found", detail: "not found" }, 404);
      return h(body, url);
    }),
  );
}

beforeEach(() => {
  act(() => setStateForTests({ workers: [] }));
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("lib/wyoming", () => {
  const ctx = { range: { from: 10310, to: 10319 }, reserved: [9000, 10400], listeners: [{ id: "a", name: "Assist AR", port: 10312 }] };
  it("checks the port: range, reserved with its reason, and the listener that already has it", () => {
    expect(portError("10310", ctx)).toBeNull();
    expect(portError("10300", ctx)).toBe("Use a port from 10310–10319: only these are published.");
    expect(portError("9000", ctx)).toBe("9000 is this app's port.");
    expect(portError("10400", ctx)).toBe("10400 is used by openWakeWord.");
    // 30 Oct: 10200/10201 are free (HA's usual Wyoming ports): only the range applies to them
    expect(portError("10200", ctx)).toBe("Use a port from 10310–10319: only these are published.");
    expect(portError("10200", { ...ctx, range: { from: 10200, to: 10302 } })).toBeNull();
    expect(portError("10201", { ...ctx, range: { from: 10200, to: 10302 } })).toBeNull();
  });
  it("builds the port hint from the reserved ports (10200/10201 no longer listed)", () => {
    expect(portHint([10400, 9000, 1234, 9001, 10320])).toBe("Free. Not 1234, 9000, 9001, 10320 or 10400.");
    expect(portHint([9000])).toBe("Free. Not 9000.");
    expect(portHint([])).toBe("Free.");
    expect(portError("10312", ctx)).toBe("Port 10312 is used by Assist AR.");
    expect(portError("10312", { ...ctx, selfId: "a" })).toBeNull();
    expect(portError("abc", ctx)).toMatch(/Use a port/);
  });
  it("checks the name (case-insensitive unique, 1–40)", () => {
    expect(nameError("assist ar", ctx.listeners)).toBe("“assist ar” is already used. Pick another name.");
    expect(nameError("", [])).toMatch(/name/);
    expect(nameError("x".repeat(41), [])).toMatch(/40/);
  });
  it("accepts IPs and ranges only", () => {
    expect(isIpOrCidr("192.168.1.60")).toBe(true);
    expect(isIpOrCidr("192.168.1.0/24")).toBe(true);
    expect(isIpOrCidr("192.168.1.300")).toBe(false);
    expect(isIpOrCidr("fd00::1/64")).toBe(true);
    expect(isIpOrCidr("home")).toBe(false);
  });
  it("maps state + reason to a pill and a strip (56c / 56f / 56j / 60a)", () => {
    expect(listenerStatus(listener())).toMatchObject({ tone: "ok", text: "Listening" });
    expect(listenerStatus(listener({ enabled: false, state: "off" }))).toMatchObject({ tone: "idle", text: "Off" });
    expect(listenerStatus(listener({ state: "error", reason: "needs_allowlist" }))).toMatchObject({ text: "Not listening", strip: { kind: "refused" } });
    expect(listenerStatus(listener({ state: "error", reason: "port_in_use" }))).toMatchObject({ text: "Port in use" });
    expect(listenerStatus(speak({ engine_state: { ready: false, reason: "model_missing" } }))).toMatchObject({ tone: "bad", text: "Engine missing" });
    expect(headerPill([listener(), speak()])).toMatchObject({ tone: "ok", text: "2 listening" });
    expect(headerPill([listener({ state: "error", reason: "port_in_use" }), speak()])).toMatchObject({ tone: "bad", text: "1 not listening" });
    expect(headerPill([])).toMatchObject({ text: "Off" });
  });
  it("says each result in words; a tts result never needs the text", () => {
    expect(sttOutcome({ outcome: "busy" } as never).text).toBe("Busy · Home Assistant got an error");
    expect(ttsOutcome({ outcome: "ok", parts: 9 } as never)).toMatchObject({ text: "Spoken", sub: "in 9 parts" });
    expect(ttsOutcome({ outcome: "text_too_long" } as never).text).toBe("Too long · refused");
    expect(voiceShort("af_heart")).toBe("Heart");
    expect(voiceShort("bf_isabella")).toBe("Isabella");
  });
});

describe("Home Assistant card — empty, presets and the form", () => {
  it("shows No listeners yet with the presets this machine can run (Speak AR on Supertonic 3 even without the GPU worker)", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview()), "GET /api/tts/models": () => json({ models: [PARADEE, SUPERTONIC], sample: { en: "Hello", ar: "مرحبًا" } }) });
    render(<HomeAssistantCard />);
    expect(await screen.findByText("No listeners yet")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Home Assistant (Wyoming)" })).toBeInTheDocument();
    expect(screen.getByText("speech-to-text and text-to-speech for Assist")).toBeInTheDocument();
    const pres = screen.getAllByRole("button", { name: /:\d{5}$/ }).map((b) => b.textContent);
    expect(pres).toEqual(["English · Whisper Turbo :10310", "Arabic · Whisper Large-v3 :10312", "Speak · English · Paradee (Heart) :10314", "Speak · Arabic · Supertonic 3 (Female) :10316"]);
    // KPI-free card; the proxy card follows it (#64). Without /api/lm-proxy it says so and can't be switched on.
    expect(screen.getByRole("heading", { name: "LM Studio proxy" })).toBeInTheDocument();
    expect(await screen.findByText(/to use the LM Studio proxy/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "LM Studio proxy on" })).toBeDisabled();
  });

  it("a preset fills in the form; Add listener is disabled while it is open (one primary)", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": () => json({ models: [PARADEE, SUPERTONIC], sample: { en: "Hello", ar: "x" } }),
      "POST /api/wyoming/listeners": (b) => json(listener({ ...b, id: "new" }), 201),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "English · Whisper Turbo :10310" }));
    const form = screen.getByRole("form", { name: "New listener" });
    expect(within(form).getByDisplayValue("Assist EN")).toBeInTheDocument();
    expect(within(form).getByDisplayValue("10310")).toBeInTheDocument();
    const add = screen.getAllByRole("button", { name: "Add listener" });
    expect(add[0]).toBeDisabled(); // the header button
    fireEvent.change(within(form).getByLabelText("Add an address"), { target: { value: "192.168.1.60" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add" }));
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/wyoming/listeners")).toBe(true));
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.body).toEqual({ type: "stt", name: "Assist EN", port: 10310, language: "en", engine: "whisper", allow: ["192.168.1.60"], allow_any: false, model: "turbo", worker_id: null, vocabulary: true, keep_in_history: false });
  });

  it("56e: Arabic keeps the English-only engines off and moves to Large-v3", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview()), "GET /api/tts/models": () => json({ models: [PARADEE, SUPERTONIC], sample: { en: "", ar: "" } }) });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add listener" }));
    const form = screen.getByRole("form", { name: "New listener" });
    const eng = within(form).getByRole("radiogroup", { name: "Engine" });
    expect(within(eng).getByRole("radio", { name: /Whisper Turbo/ })).toBeChecked();
    fireEvent.click(within(form).getByRole("button", { name: "Arabic" }));
    expect(within(eng).getByRole("radio", { name: /Whisper Large-v3/ })).toBeChecked();
    expect(within(eng).getByRole("radio", { name: /Parakeet v2/ })).toBeDisabled();
    expect(within(eng).queryByRole("radio", { name: /LFM3-Audio/ })).toBeNull(); // Supertonic S5: LFM3 retired
    expect(within(eng).getAllByRole("radio")).toHaveLength(3);
    expect(within(eng).getAllByText("English only: pick Whisper for Arabic")).toHaveLength(1);
  });

  it("56d: client validation marks the fields in red; a server 422 lands on its field", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [listener()] })),
      "GET /api/tts/models": () => json({ models: [PARADEE], sample: { en: "", ar: "" } }),
      "POST /api/wyoming/listeners": () => json({ error: "port taken", detail: "port taken", code: "port_taken", field: "port" }, 422),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add listener" }));
    const form = screen.getByRole("form", { name: "New listener" });
    const [name, port] = [within(form).getAllByRole("textbox")[0], within(form).getAllByRole("textbox")[1]];
    fireEvent.change(name, { target: { value: "assist en" } });
    fireEvent.change(port, { target: { value: "10300" } });
    fireEvent.change(within(form).getByLabelText("Add an address"), { target: { value: "192.168.1.300" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    expect(within(form).getByText("“assist en” is already used. Pick another name.")).toBeInTheDocument();
    expect(within(form).getByText("Use a port from 10310–10319: only these are published.")).toBeInTheDocument();
    expect(within(form).getByText("“192.168.1.300” is not an IP address or range.")).toBeInTheDocument();
    expect(within(form).getByText("Fix the 3 fields marked in red.")).toBeInTheDocument();
    expect(name).toHaveAttribute("aria-invalid", "true");
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    // fix them; the server still refuses the port
    fireEvent.change(name, { target: { value: "Kitchen" } });
    fireEvent.change(port, { target: { value: "10311" } });
    fireEvent.change(within(form).getByLabelText("Add an address"), { target: { value: "" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    expect(await within(form).findByText("Port 10311 is already used.")).toBeInTheDocument();
  });

  it("60a/60c: a Text-to-speech listener has voice cards with Play, no Dictionary or History, and posts the voice", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": () => json({ models: [PARADEE, SUPERTONIC], sample: { en: "Hello, I'm your Home Assistant voice. The kitchen light is on.", ar: "" } }),
      "POST /api/wyoming/listeners": (b) => json(speak(b), 201),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Speak · English · Paradee (Heart) :10314" }));
    const form = screen.getByRole("form", { name: "New listener" });
    expect(within(form).getByRole("button", { name: "Text-to-speech" })).toHaveAttribute("aria-pressed", "true");
    // Supertonic S3: Arabic (Supertonic 3, CPU) is spoken here too, even without the GPU worker
    expect(within(form).getByRole("button", { name: "Arabic" })).toBeEnabled();
    expect(within(form).queryByText(/runs on the Linux GPU worker/)).toBeNull();
    const voices = within(form).getByRole("radiogroup", { name: /Default voice/ });
    expect(within(voices).getAllByRole("radio")).toHaveLength(4);
    expect(within(voices).getByRole("radio", { name: /Heart/ })).toBeChecked();
    expect(within(voices).getByText("UTMOS 4.40")).toBeInTheDocument();
    expect(within(form).getByRole("button", { name: "Play a sample of Fable" })).toBeEnabled();
    expect(within(form).queryByText(/Use Dictionary terms/)).toBeNull();
    expect(within(form).queryByText(/Keep in History/)).toBeNull();
    expect(within(form).getByText(/never saved or logged/)).toBeInTheDocument();
    fireEvent.click(within(voices).getByRole("radio", { name: /Fable/ }));
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/wyoming/listeners")).toBe(true));
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ type: "tts", name: "Speak EN", port: 10314, language: "en", engine: "paradee", allow: [], allow_any: false, voice: "bm_fable" });
  });

  it("Play is off until the voice is downloaded, and says why", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview()), "GET /api/tts/models": () => json({ models: [{ ...PARADEE, state: "absent" }], sample: { en: "", ar: "" } }) });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: /Speak · English/ }));
    expect(screen.getByRole("button", { name: "Play a sample of Heart" })).toBeDisabled();
    expect(screen.getByText(/Download Paradee first/)).toBeInTheDocument();
  });
});

describe("Home Assistant card — listeners", () => {
  it("lists both kinds; only the text-to-speech row carries the tag; the header counts them", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [listener(), speak()] })), "GET /api/tts/models": () => json({ models: [PARADEE], sample: { en: "", ar: "" } }) });
    render(<HomeAssistantCard />);
    const table = await screen.findByRole("table");
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).queryByText("Text-to-speech")).toBeNull();
    expect(within(rows[1]).getByText("Text-to-speech")).toBeInTheDocument();
    expect(within(rows[1]).getByText("voice: Heart · CPU")).toBeInTheDocument();
    expect(screen.getByText("2 listening")).toBeInTheDocument();
  });

  it("56f: a refused listener offers to add the last caller, and Allow any asks first", async () => {
    const refused = listener({ state: "error", reason: "needs_allowlist", allow: [], last_denied: { at: "2026-10-30T10:00:00Z", peer: "192.168.1.60" } });
    mockApi({
      "GET /api/wyoming": () => json(overview({ bind: "192.168.1.50", listeners: [refused], warnings: ["needs_allowlist:l1"] })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      "PATCH /api/wyoming/listeners/l1": (b) => json(listener({ ...b })),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByText("1 not listening")).toBeInTheDocument();
    expect(screen.getByText(/this port is open to your network and has no allowlist/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Allow any address…" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("Anyone on your network will be able to use this listener.");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("button", { name: "Add 192.168.1.60" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ allow: ["192.168.1.60"] }));
  });

  it("56j/60a: port in use and a missing voice each get their strip and way out", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [listener({ state: "error", reason: "port_in_use", port: 10312 }), speak({ engine_state: { ready: false, reason: "model_missing" } })] })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByText("Port 10312 is in use by another program on this machine.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Edit port" })).toBeInTheDocument();
    expect(screen.getByText("Paradee isn't downloaded on this machine.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open Workers & models" })).toBeInTheDocument();
    expect(screen.getByText("2 not listening")).toBeInTheDocument();
  });

  it("the switch starts and stops one listener", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [listener()] })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      "POST /api/wyoming/listeners/l1/stop": () => json(listener({ enabled: false, state: "off" })),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Assist EN on" }));
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "Assist EN on" })).not.toBeChecked());
    expect(calls.some((c) => c.url === "/api/wyoming/listeners/l1/stop")).toBe(true);
  });

  it("56g/60c: Test says passed or failed in words; a voice test can be played", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [listener(), speak()] })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      "POST /api/wyoming/listeners/l1/test": () => json({ info_ok: true, languages: ["en"], transcript_ok: true, latency_ms: 412, error: null }),
      "POST /api/wyoming/listeners/t1/test": () => json({ kind: "tts", info_ok: true, program: "Speak EN", voices: [], voice: "af_heart", parts: 1, audio_sec: 3.4, gen_ms: 210, first_audio_ms: 120, ok: true, error: null, audio_url: "/api/wyoming/listeners/t1/test.wav" }),
    });
    render(<HomeAssistantCard />);
    const tests = await screen.findAllByRole("button", { name: "Test" });
    fireEvent.click(tests[0]);
    fireEvent.click(tests[1]);
    expect(await screen.findByText(/answered as English · 412 ms/)).toBeInTheDocument();
    expect(await screen.findByText(/spoke the sample with Heart · 3.4 s of audio, generated in 210 ms/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Play the test audio" })).toBeInTheDocument();
  });

  it("56h/56i/60d: Details — steps with Copy once Network access is on; tts requests show lengths, never text", async () => {
    const stt = listener({ recent: [{ at: "2026-10-30T10:02:11Z", peer: "192.168.1.60", audio_sec: 2.1, language: "en", engine: "whisper", model: "turbo", worker: null, fallback_from: null, latency_ms: 380, outcome: "ok", chars: 25, heard: "turn on the kitchen light", gpu: null }] });
    const tts = speak({
      recent: [
        { at: "2026-10-30T10:02:12Z", peer: "192.168.1.60", chars: 1240, voice: "af_heart", voice_source: "default", parts: 9, audio_sec: 74, gen_ms: 5100, first_audio_ms: 160, engine: "paradee", outcome: "ok" },
        { at: "2026-10-30T09:55:02Z", peer: "192.168.1.60", chars: 64, voice: "bm_fable", voice_source: "ha", parts: 1, audio_sec: 3.9, gen_ms: 270, first_audio_ms: 120, engine: "paradee", outcome: "ok" },
      ],
    });
    mockApi({
      "GET /api/wyoming": () => json(overview({ bind: "192.168.1.50", listeners: [stt, tts] })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Details for Assist EN" }));
    expect(screen.getByText("“turn on the kitchen light”")).toBeInTheDocument();
    expect(screen.getAllByText("192.168.1.50").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Copy host" })).toBeInTheDocument();
    expect(screen.getByText(/Not saved to History/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Details for Speak EN" }));
    expect(screen.getByText("in 9 parts")).toBeInTheDocument();
    expect(screen.getByText("asked by Home Assistant")).toBeInTheDocument();
    expect(screen.getByText(/Only the length is kept, never the text/)).toBeInTheDocument();
    expect(screen.getByText(/Already use Paradee on the Pi\?/)).toBeInTheDocument();
  });

  it("56h: before Network access is on, the steps say so instead of a host", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [listener()] })), "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }) });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Details for Assist EN" }));
    expect(screen.getByText("Turn on Network access first")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Copy host" })).toBeNull();
  });

  it("56k: on a Mac with network access on, the note shows and allowlist chips say they are not checked", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ bind: "192.168.1.50", platform: "darwin", peer_visible: false, warnings: ["mac_peer_hidden"], listeners: [listener()] })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByText("This Mac can't see who is connecting")).toBeInTheDocument();
    expect(screen.getByText("not checked on a Mac")).toBeInTheDocument();
  });

  it("loads under StrictMode (the dev double mount must not drop the answers)", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [listener()] })), "GET /api/tts/models": () => json({ models: [PARADEE], sample: { en: "", ar: "" } }) });
    render(<StrictMode><HomeAssistantCard /><VoicesCard /></StrictMode>);
    expect(await screen.findByText("1 listening")).toBeInTheDocument();
    expect(await screen.findByText("Voices · text-to-speech")).toBeInTheDocument();
  });

  it("an app without the Wyoming API says so instead of crashing", async () => {
    mockApi({});
    render(<HomeAssistantCard />);
    expect(await screen.findByText("Not available in this app version.")).toBeInTheDocument();
  });
});

describe("56b network access", () => {
  it("MW3 not deployed (404): the row shows the current state and the button is disabled with the reason", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview()), "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }) });
    render(<HomeAssistantCard />);
    expect(await screen.findByText("Network access · Only this machine")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Let Home Assistant reach this machine…" })).toBeDisabled();
    expect(screen.getByText("This app version can't change network access. Update the app (make up).")).toBeInTheDocument();
  });

  it("opens the address panel (helper addresses, Docker/VPN greyed), applies, and shows the live steps", async () => {
    let n = network();
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      "GET /api/wyoming/network": () => json(n),
      "POST /api/wyoming/network": (b) => {
        n = network({ state: "applying", action: { id: "a1", action: "wyoming_network", status: "running", steps: [{ key: "save", label: "Saving settings", status: "done" }, { key: "restart", label: "Restarting the app", status: "running" }, { key: "check", label: "Checking the ports", status: "pending" }], error: null, code: null, params: { mode: "lan", bind: b.bind, ports: b.ports } } });
        return json({ id: "a1", network: n }, 202);
      },
    });
    render(<HomeAssistantCard />);
    const open = await screen.findByRole("button", { name: "Let Home Assistant reach this machine…" });
    await waitFor(() => expect(open).toBeEnabled());
    fireEvent.click(open);
    const region = screen.getByRole("region", { name: "Which address should Home Assistant use?" });
    expect(within(region).getByRole("radio", { name: /192\.168\.1\.50/ })).toBeChecked();
    expect(within(region).getByRole("radio", { name: /172\.17\.0\.1/ })).toBeDisabled();
    expect(within(region).getByText("Docker's internal network: Home Assistant can't reach it")).toBeInTheDocument();
    expect(within(region).getByText("VPN address, not your home network")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Add listener" })[0]).toBeDisabled();
    fireEvent.click(within(region).getByRole("radio", { name: /192\.168\.1\.70/ }));
    fireEvent.click(within(region).getByRole("button", { name: "Apply — restarts the app (about 10 s)" }));
    expect(await screen.findByRole("region", { name: "Opening ports" })).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ mode: "lan", bind: "192.168.1.70", ports: { from: 10310, to: 10319 } });
    expect(screen.getByText("Restarting the app")).toBeInTheDocument();
    expect(screen.getByText("this page reconnects by itself (about 10 s)")).toBeInTheDocument();
  });

  it("refused while a job runs: Wait and apply automatically sends wait: true", async () => {
    let posts = 0;
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      "GET /api/wyoming/network": () => json(network()),
      "POST /api/wyoming/network": (b) => {
        posts++;
        if (!b.wait) return json({ error: "jobs running", detail: "jobs running", code: "jobs_running", count: 1 }, 409);
        return json({ pending: true, network: network({ state: "pending", pending: { mode: "lan", bind: b.bind, ports: b.ports, since: "x" } }) }, 202);
      },
    });
    render(<HomeAssistantCard />);
    const open = await screen.findByRole("button", { name: "Let Home Assistant reach this machine…" });
    await waitFor(() => expect(open).toBeEnabled());
    fireEvent.click(open);
    fireEvent.click(screen.getByRole("button", { name: "Apply — restarts the app (about 10 s)" }));
    expect(await screen.findByText("A transcription is running — try again when it finishes.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Apply — restarts the app (about 10 s)" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Wait and apply automatically" }));
    await waitFor(() => expect(posts).toBe(2));
    expect(calls.filter((c) => c.method === "POST")[1].body).toMatchObject({ mode: "lan", wait: true });
  });

  it("LAN on: amber row with Change… and Turn off (Turn off posts mode local)", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ bind: "192.168.1.50" })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      "GET /api/wyoming/network": () => json(network({ state: "lan", bind: "192.168.1.50" })),
      "POST /api/wyoming/network": () => json({ changed: false, network: network() }),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByText(/Network access · Your network ·/)).toBeInTheDocument();
    const off = screen.getByRole("button", { name: "Turn off" });
    await waitFor(() => expect(off).toBeEnabled());
    fireEvent.click(off);
    await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ mode: "local" }));
    expect(await screen.findByText("Only this machine can reach the listeners now.")).toBeInTheDocument();
  });
});

describe("60b Voices group", () => {
  it("lists the voice models with size, licence and voices; removing one in use asks first, then forces", async () => {
    const used = { ...PARADEE, used_by: [{ id: "t1", name: "Speak EN", enabled: true }] };
    mockApi({
      "GET /api/tts/models": () => json({ models: [used, SUPERTONIC], sample: { en: "", ar: "" } }),
      "DELETE /api/tts/models/paradee-8m-v1.2": () => json({ removed: true, stopped: [{ id: "t1", name: "Speak EN" }] }),
    });
    render(<VoicesCard />);
    expect(await screen.findByText("Voices · text-to-speech")).toBeInTheDocument();
    expect(screen.getByText("8.46 MB")).toBeInTheDocument();
    expect(screen.getByText("used by Speak EN")).toBeInTheDocument();
    expect(screen.getByText("not available here")).toBeInTheDocument();
    expect(screen.queryByText(/Linux GPU worker|LFM3/)).toBeNull();
    expect(screen.getByText(/Paradee · Apache-2.0 · rev ed2934d/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove Paradee from disk" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("This will stop Speak EN.");
    fireEvent.click(screen.getByRole("button", { name: "Stop and remove" }));
    await waitFor(() => expect(calls.find((c) => c.method === "DELETE")?.url).toBe("/api/tts/models/paradee-8m-v1.2?force=1"));
  });

  it("not downloaded → Download · size; a failed checksum offers Retry", async () => {
    mockApi({
      "GET /api/tts/models": () => json({ models: [{ ...PARADEE, state: "absent" }, { ...PARADEE, id: "x", label: "Other", state: "failed", reason: "Download failed — the file didn't match its checksum." }], sample: { en: "", ar: "" } }),
      "POST /api/tts/models/paradee-8m-v1.2/download": () => json({ ...PARADEE, state: "downloading" }, 202),
    });
    render(<VoicesCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Download · 8.46 MB" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/download"))).toBe(true));
    expect(screen.getByText(/didn't match its checksum/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry download" })).toBeInTheDocument();
  });
});

describe("MU56 fix round (review W1–W6, S1–S10, QA-3)", () => {
  it("W4: on a Mac (caller hidden) the one-click Add <peer> is never offered", async () => {
    const refused = listener({ state: "error", reason: "needs_allowlist", allow: [], last_denied: { at: "2026-10-30T10:00:00Z", peer: "172.17.0.1" } });
    mockApi({
      "GET /api/wyoming": () => json(overview({ bind: "192.168.1.50", platform: "darwin", peer_visible: false, warnings: ["mac_peer_hidden"], listeners: [refused] })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByRole("button", { name: "Add an address…" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add 172.17.0.1" })).toBeNull();
  });

  it("W5: a name-only edit of a listener on the default model (null) sends only the name", async () => {
    const l = listener({ model: null });
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [l] })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      "PATCH /api/wyoming/listeners/l1": (b) => json({ ...l, ...b }),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist EN" }));
    const form = screen.getByRole("form", { name: "Edit listener" });
    expect(within(form).getByRole("radio", { name: /Whisper Turbo/ })).toBeChecked(); // null shows as the default card
    fireEvent.change(within(form).getByRole("textbox", { name: /^Name/ }), { target: { value: "Kitchen" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ name: "Kitchen" }));
  });

  it("W5: an alias model (large-v3-turbo) is not a change", async () => {
    const l = listener({ model: "large-v3-turbo" });
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [l] })), "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }) });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist EN" }));
    fireEvent.click(within(screen.getByRole("form", { name: "Edit listener" })).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("form", { name: "Edit listener" })).toBeNull());
    expect(calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  it("S2: ticking Allow any in the form asks first; Escape cancels it", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview()), "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }) });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add listener" }));
    const box = screen.getByRole("checkbox", { name: /Allow any address on my network/ });
    fireEvent.click(box);
    const dlg = screen.getByRole("alertdialog");
    expect(box).not.toBeChecked();
    fireEvent.keyDown(dlg, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(box).not.toBeChecked();
    fireEvent.click(box);
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Allow any address" }));
    expect(box).toBeChecked();
  });

  it("QA-3: Escape closes the row's Allow-any confirm and focus returns to its button; Cancel in the form returns focus to Edit", async () => {
    const refused = listener({ state: "error", reason: "needs_allowlist", allow: [] });
    mockApi({ "GET /api/wyoming": () => json(overview({ bind: "192.168.1.50", listeners: [refused] })), "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }) });
    render(<HomeAssistantCard />);
    const anyBtn = await screen.findByRole("button", { name: "Allow any address…" });
    anyBtn.focus();
    fireEvent.click(anyBtn);
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    await waitFor(() => expect(anyBtn).toHaveFocus());
    const edit = screen.getByRole("button", { name: "Edit Assist EN" });
    edit.focus();
    fireEvent.click(edit);
    expect(screen.getByRole("button", { name: "Edit Assist EN" })).toBeDisabled(); // S5: an open form is never replaced
    fireEvent.click(within(screen.getByRole("form", { name: "Edit listener" })).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Edit Assist EN" })).toHaveFocus());
  });

  it("S4: a field error is the input's description", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview()), "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }) });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add listener" }));
    const form = screen.getByRole("form", { name: "New listener" });
    const port = within(form).getByRole("textbox", { name: /^Port/ });
    fireEvent.change(port, { target: { value: "9000" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    expect(port).toHaveAccessibleDescription(/9000 is this app's port\./);
  });

  it("W2: a failed network read that is not a 404 keeps the last state (the row stays usable)", async () => {
    let fail = false;
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      "GET /api/wyoming/network": () => (fail ? json({ error: "boom", detail: "boom" }, 502) : json(network())),
    });
    const r = render(<HomeAssistantCard active={false} />);
    const btn = await screen.findByRole("button", { name: "Let Home Assistant reach this machine…" });
    await waitFor(() => expect(btn).toBeEnabled());
    fail = true;
    r.rerender(<HomeAssistantCard active />); // W6: becoming active reads at once
    await waitFor(() => expect(calls.filter((c) => c.url === "/api/wyoming/network").length).toBeGreaterThanOrEqual(2));
    expect(screen.getByRole("button", { name: "Let Home Assistant reach this machine…" })).toBeEnabled();
    expect(screen.queryByText(/This app version can't change network access/)).toBeNull();
  });

  it("low: not_published and bad_port_range are said in words; 0.0.0.0 is never the Host", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ bind: "0.0.0.0", warnings: ["not_published", "bad_port_range"], listeners: [listener()] })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      "GET /api/wyoming/network": () => json(network({ state: "lan", bind: "0.0.0.0" })),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByText(/listener ports aren't published yet/)).toBeInTheDocument();
    expect(screen.getByText(/saved port range isn't valid/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Details for Assist EN" }));
    const det = document.querySelector(".ha-det")!;
    expect(det.textContent).not.toContain("0.0.0.0");
    expect(det.textContent).toContain("192.168.1.50");
  });
});

describe("MU56 delta review (W-a, W-b, W-d, W1, W3)", () => {
  it("W-a + W1: a toggle during a pending read neither stops later reads nor lets the stale answer win", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let release: (() => void) | null = null;
      let hang = false;
      let gets = 0;
      mockApi({
        "GET /api/wyoming": () => {
          gets++;
          const body = json(overview({ listeners: [listener()] })); // the stale view: still enabled
          if (!hang) return body;
          return new Promise<Response>((res) => (release = () => res(body)));
        },
        "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
        "POST /api/wyoming/listeners/l1/stop": () => json(listener({ enabled: false, state: "off" })),
      });
      render(<HomeAssistantCard active />);
      const sw = await screen.findByRole("checkbox", { name: "Assist EN on" });
      hang = true;
      emitChange("wyoming"); // #69: a change event starts the read, which hangs
      await act(async () => {
        vi.advanceTimersByTime(CHANGE_DEBOUNCE_MS);
      });
      const before = gets;
      fireEvent.click(sw); // write while the read is in flight
      await waitFor(() => expect(screen.getByRole("checkbox", { name: "Assist EN on" })).not.toBeChecked());
      hang = false;
      await act(async () => {
        release?.();
      });
      // W1: the older answer (enabled) is dropped
      expect(screen.getByRole("checkbox", { name: "Assist EN on" })).not.toBeChecked();
      // W-a: the next change is still read
      emitChange("wyoming");
      await act(async () => {
        vi.advanceTimersByTime(CHANGE_DEBOUNCE_MS);
      });
      await waitFor(() => expect(gets).toBeGreaterThan(before));
    } finally {
      vi.useRealTimers();
    }
  });

  it("W-b: a failed retry from the Turn off strip is shown, and a second Turn off replaces the old message", async () => {
    let n = 0;
    mockApi({
      "GET /api/wyoming": () => json(overview({ bind: "192.168.1.50" })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      "GET /api/wyoming/network": () => json(network({ state: "lan", bind: "192.168.1.50" })),
      "POST /api/wyoming/network": () => {
        n++;
        if (n === 1) return json({ error: "jobs running", detail: "x", code: "jobs_running", count: 1 }, 409);
        if (n === 2) return json({ error: "helper offline", detail: "x", code: "helper_offline" }, 503);
        return json({ error: "already", detail: "x", code: "already_pending" }, 409);
      },
    });
    render(<HomeAssistantCard />);
    const off = await screen.findByRole("button", { name: "Turn off" });
    await waitFor(() => expect(off).toBeEnabled());
    fireEvent.click(off);
    fireEvent.click(await screen.findByRole("button", { name: "Wait and apply automatically" }));
    expect(await screen.findByText(/The host helper isn't running/)).toBeInTheDocument();
    expect(screen.getByText("Couldn't change network access.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    expect(await screen.findByText(/A change is already waiting/)).toBeInTheDocument();
    expect(screen.queryByText(/The host helper isn't running/)).toBeNull();
  });

  it("W-c: restart_needed and env_differs_from_running say to restart the app", async () => {
    const { netErrorText } = await import("../lib/wyoming");
    expect(netErrorText("env_differs_from_running", null, "")).toMatch(/Restart the app \(make up\)/);
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      "GET /api/wyoming/network": () => json(network({ state: "restart_needed" })),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByText(/Restart the app \(make up\) to use them\./)).toBeInTheDocument();
  });

  it("W3: Stop while a sample is loading aborts the request", async () => {
    let signal: AbortSignal | undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/wyoming") return json(overview());
        if (url === "/api/tts/models") return json({ models: [PARADEE], sample: { en: "Hello", ar: "" } });
        if (url === "/api/tts/sample") {
          signal = init?.signal ?? undefined;
          return new Promise<Response>((_, rej) => signal?.addEventListener("abort", () => rej(Object.assign(new Error("aborted"), { name: "AbortError" }))));
        }
        return json({ error: "nf" }, 404);
      }),
    );
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: /Speak · English/ }));
    fireEvent.click(screen.getByRole("button", { name: "Play a sample of Puck" }));
    fireEvent.click(await screen.findByRole("button", { name: "Stop loading the Puck sample" }));
    await waitFor(() => expect(signal?.aborted).toBe(true));
    expect(screen.getByRole("button", { name: "Play a sample of Puck" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("W-d: Escape closes the voice remove confirm and focus returns to Remove", async () => {
    mockApi({ "GET /api/tts/models": () => json({ models: [PARADEE], sample: { en: "", ar: "" } }) });
    render(<VoicesCard />);
    const rm = await screen.findByRole("button", { name: "Remove Paradee from disk" });
    fireEvent.click(rm);
    const outer = vi.fn();
    document.addEventListener("keydown", outer);
    fireEvent.keyDown(screen.getByRole("alertdialog"), { key: "Escape" });
    document.removeEventListener("keydown", outer);
    expect(outer).not.toHaveBeenCalled(); // stopPropagation
    expect(screen.queryByRole("alertdialog")).toBeNull();
    await waitFor(() => expect(screen.getByRole("button", { name: "Remove Paradee from disk" })).toHaveFocus());
  });
});

describe("bind_all (live bind 0.0.0.0)", () => {
  it("says 'Open on all network addresses' and never offers 0.0.0.0 as a choice", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ bind: "0.0.0.0" })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      "GET /api/wyoming/network": () =>
        json({ ...network({ state: "lan", bind: "0.0.0.0", warnings: ["all_addresses"] }), bind_all: true, addresses: [...network().addresses, { address: "0.0.0.0", iface: null, kind: "other", usable: true, reason: null, recommended: false }] }),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByText(/Open on all network addresses/)).toBeInTheDocument();
    const change = screen.getByRole("button", { name: "Change…" });
    await waitFor(() => expect(change).toBeEnabled());
    fireEvent.click(change);
    const region = screen.getByRole("region", { name: "Which address should Home Assistant use?" });
    expect(within(region).queryByRole("radio", { name: /0\.0\.0\.0/ })).toBeNull();
    expect(within(region).getByRole("radio", { name: /192\.168\.1\.50/ })).toBeChecked();
  });
});

describe("MU56 final review (W1, W2, S1, S4, S5, S6, S11)", () => {
  const noVoices = () => json({ models: [], sample: { en: "", ar: "" } });
  const writes = () => calls.filter((c) => c.method !== "GET");

  it("W1: with a live 0.0.0.0 bind a listener error says 'every network address' and 0.0.0.0 is never shown", async () => {
    const bad = listener({ state: "error", reason: "bind_failed" });
    expect(stripText(bad, "bind", { workerName: "x", bind: "0.0.0.0" }).b).toBe("Couldn't open port 10310 on every network address.");
    expect(stripText(bad, "bind", { workerName: "x", bind: "192.168.1.50" }).b).toBe("Couldn't open port 10310 on 192.168.1.50.");
    mockApi({
      "GET /api/wyoming": () => json(overview({ bind: "0.0.0.0", listeners: [bad] })),
      "GET /api/tts/models": noVoices,
      "GET /api/wyoming/network": () => json({ ...network({ state: "lan", bind: "0.0.0.0", warnings: ["all_addresses"] }), bind_all: true }),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByText("Couldn't open port 10310 on every network address.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Details for Assist EN" }));
    expect(document.body.textContent).not.toMatch(/0\.0\.0\.0/);
  });

  it("W2: a pending change blocked by a listener outside the new range names it and keeps Don't wait", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [listener({ port: 10319 })] })),
      "GET /api/tts/models": noVoices,
      "GET /api/wyoming/network": () =>
        json(network({ state: "pending", pending: { mode: "lan", bind: "192.168.1.50", ports: { from: 10310, to: 10315 }, since: null, blocked: { code: "listeners_outside_range", ids: ["l1"] } } })),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByText(/Assist EN uses a port outside the new range\. Change its port or turn it off first, or keep the range\./)).toBeInTheDocument();
    expect(screen.queryByText("Waiting for the transcription to finish.")).toBeNull();
    expect(screen.getByRole("button", { name: "Don't wait" })).toBeEnabled();
    expect(netErrorText("listeners_outside_range", { names: ["Assist EN", "Speak EN"] }, "")).toMatch(/^Assist EN and Speak EN use ports outside the new range/);
  });

  it("W2: a 409 listeners_outside_range from the panel names the blocking listeners", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [listener(), speak()] })),
      "GET /api/tts/models": noVoices,
      "GET /api/wyoming/network": () => json(network()),
      "POST /api/wyoming/network": () => json({ error: "outside", detail: "outside", code: "listeners_outside_range", ids: ["l1", "t1"] }, 409),
    });
    render(<HomeAssistantCard />);
    const open = await screen.findByRole("button", { name: "Let Home Assistant reach this machine…" });
    await waitFor(() => expect(open).toBeEnabled());
    fireEvent.click(open);
    fireEvent.click(screen.getByRole("button", { name: "Apply — restarts the app (about 10 s)" }));
    expect(await screen.findByText(/Assist EN and Speak EN use ports outside the new range/)).toBeInTheDocument();
  });

  it("S1: a hung GET is aborted after ~15 s and the next change event reads again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let hang = false;
      let gets = 0;
      const signals: AbortSignal[] = [];
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          const url = String(input);
          if (url === "/api/tts/models") return noVoices();
          if (url === "/api/wyoming/network") return json(network());
          if (url === "/api/wyoming") {
            gets++;
            if (!hang) return json(overview({ listeners: [listener()] }));
            const sig = init?.signal;
            if (sig) signals.push(sig);
            return new Promise<Response>((_, rej) => sig?.addEventListener("abort", () => rej(Object.assign(new Error("aborted"), { name: "AbortError" }))));
          }
          return json({ error: "nf" }, 404);
        }),
      );
      render(<HomeAssistantCard active />);
      await screen.findByRole("checkbox", { name: "Assist EN on" });
      hang = true;
      emitChange("wyoming"); // #69: the read starts and hangs
      await act(async () => {
        vi.advanceTimersByTime(CHANGE_DEBOUNCE_MS);
      });
      const hung = gets;
      expect(signals).toHaveLength(1);
      await act(async () => {
        vi.advanceTimersByTime(15_000);
      });
      expect(signals[0].aborted).toBe(true);
      hang = false;
      emitChange("wyoming");
      await act(async () => {
        vi.advanceTimersByTime(CHANGE_DEBOUNCE_MS);
      });
      await waitFor(() => expect(gets).toBeGreaterThan(hung));
      // the card kept its last state
      expect(screen.getByRole("checkbox", { name: "Assist EN on" })).toBeChecked();
    } finally {
      vi.useRealTimers();
    }
  });

  it("S1: a load that never settles (signal ignored) is treated as dead after ~20 s", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let hang = false;
      let gets = 0;
      mockApi({
        "GET /api/wyoming": () => {
          gets++;
          return hang ? new Promise<Response>(() => undefined) : json(overview({ listeners: [listener()] }));
        },
        "GET /api/tts/models": noVoices,
        "GET /api/wyoming/network": () => json(network()),
      });
      render(<HomeAssistantCard active />);
      await screen.findByRole("checkbox", { name: "Assist EN on" });
      hang = true;
      emitChange("wyoming");
      await act(async () => {
        vi.advanceTimersByTime(CHANGE_DEBOUNCE_MS);
      });
      const hung = gets;
      await act(async () => {
        vi.advanceTimersByTime(10_000);
      });
      emitChange("wyoming"); // still young: this change waits behind it
      await act(async () => {
        vi.advanceTimersByTime(CHANGE_DEBOUNCE_MS);
      });
      expect(gets).toBe(hung);
      hang = false;
      await act(async () => {
        vi.advanceTimersByTime(15_000);
      });
      emitChange("wyoming"); // past ~20 s: the stuck read no longer holds the next one back
      await act(async () => {
        vi.advanceTimersByTime(CHANGE_DEBOUNCE_MS);
      });
      await waitFor(() => expect(gets).toBeGreaterThan(hung));
    } finally {
      vi.useRealTimers();
    }
  });

  it("S4: a 409 helper_busy offers Wait and apply automatically, which re-sends with wait: true", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": noVoices,
      "GET /api/wyoming/network": () => json(network()),
      "POST /api/wyoming/network": (b) =>
        b.wait
          ? json({ pending: true, network: network({ state: "pending", pending: { mode: "lan", bind: "192.168.1.50", ports: { from: 10310, to: 10319 }, since: null } }) }, 202)
          : json({ error: "busy", detail: "busy", code: "helper_busy" }, 409),
    });
    render(<HomeAssistantCard />);
    const open = await screen.findByRole("button", { name: "Let Home Assistant reach this machine…" });
    await waitFor(() => expect(open).toBeEnabled());
    fireEvent.click(open);
    fireEvent.click(screen.getByRole("button", { name: "Apply — restarts the app (about 10 s)" }));
    expect(await screen.findByText("The host helper is busy with another task.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Wait and apply automatically" }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1].body).toEqual({ mode: "lan", bind: "192.168.1.50", ports: { from: 10310, to: 10319 }, wait: true });
  });

  it("S4: Turn off refused by a busy helper offers the same wait", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ bind: "192.168.1.50" })),
      "GET /api/tts/models": noVoices,
      "GET /api/wyoming/network": () => json(network({ state: "lan", bind: "192.168.1.50" })),
      "POST /api/wyoming/network": (b) =>
        b.wait ? json({ pending: true, network: network({ state: "lan", bind: "192.168.1.50" }) }, 202) : json({ error: "busy", detail: "busy", code: "helper_busy" }, 409),
    });
    render(<HomeAssistantCard />);
    const off = await screen.findByRole("button", { name: "Turn off" });
    await waitFor(() => expect(off).toBeEnabled());
    fireEvent.click(off);
    expect(await screen.findByText("The host helper is busy with another task.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Wait and apply automatically" }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1].body).toEqual({ mode: "local", wait: true });
  });

  it("W-b: a network error from the busy panel's Wait is shown in the panel, and a retry from there works", async () => {
    let posts = 0;
    let pending: WyNetwork["pending"] = null;
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": noVoices,
      "GET /api/wyoming/network": () => json(network({ state: pending ? "pending" : "local", pending })),
      "POST /api/wyoming/network": (b) => {
        posts++;
        if (!b.wait) return json({ error: "jobs running", detail: "x", code: "jobs_running", count: 1 }, 409);
        if (posts === 2) throw new TypeError("Failed to fetch");
        pending = { mode: "lan", bind: "192.168.1.50", ports: { from: 10310, to: 10319 }, since: "2026-10-30T10:00:00Z" };
        return json({ pending: true, network: network({ state: "pending", pending }) }, 202);
      },
    });
    render(<HomeAssistantCard />);
    const open = await screen.findByRole("button", { name: "Let Home Assistant reach this machine…" });
    await waitFor(() => expect(open).toBeEnabled());
    fireEvent.click(open);
    fireEvent.click(screen.getByRole("button", { name: "Apply — restarts the app (about 10 s)" }));
    fireEvent.click(await screen.findByRole("button", { name: "Wait and apply automatically" }));
    const region = screen.getByRole("region", { name: "Which address should Home Assistant use?" });
    expect(await within(region).findByText("Couldn't reach the app. Check that it is running, then try again.")).toBeInTheDocument();
    expect(screen.queryByText("Couldn't change network access.")).toBeNull();
    const retry = within(region).getByRole("button", { name: "Wait and apply automatically" });
    await waitFor(() => expect(retry).toBeEnabled());
    fireEvent.click(retry);
    expect(await screen.findByText("Waiting for the transcription to finish.")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Which address should Home Assistant use?" })).toBeNull();
    expect(writes().map((w) => w.body.wait ?? false)).toEqual([false, true, true]);
  });

  describe("sample player", () => {
    let play: ReturnType<typeof vi.spyOn>;
    let created: string[];
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    beforeEach(() => {
      play = vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(() => Promise.resolve());
      vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
      created = [];
      URL.createObjectURL = vi.fn(() => {
        const u = `blob:sample-${created.length + 1}`;
        created.push(u);
        return u;
      });
      URL.revokeObjectURL = vi.fn();
    });
    afterEach(() => {
      cleanup(); // unmount (which stops the player) while play/pause are still stubbed
      vi.restoreAllMocks();
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
    });
    const ttsTest = () =>
      json({ kind: "tts", info_ok: true, program: "Speak EN", voices: [], voice: "af_heart", parts: 1, audio_sec: 3.4, gen_ms: 210, first_audio_ms: 120, ok: true, error: null, audio_url: "/api/wyoming/listeners/t1/test.wav" });

    it("S-c: the player stops when the tab goes inactive, and on the form's Cancel", async () => {
      mockApi({
        "GET /api/wyoming": () => json(overview({ listeners: [speak()] })),
        "GET /api/tts/models": () => json({ models: [PARADEE], sample: { en: "Hello", ar: "" } }),
        "POST /api/wyoming/listeners/t1/test": ttsTest,
      });
      const { rerender } = render(<HomeAssistantCard active />);
      fireEvent.click(await screen.findByRole("button", { name: "Test" }));
      fireEvent.click(await screen.findByRole("button", { name: "Play the test audio" }));
      expect(await screen.findByRole("button", { name: "Stop the test audio" })).toBeInTheDocument();
      rerender(<HomeAssistantCard active={false} />);
      expect(await screen.findByRole("button", { name: "Play the test audio" })).toBeInTheDocument();

      rerender(<HomeAssistantCard active />);
      fireEvent.click(screen.getByRole("button", { name: "Play the test audio" }));
      expect(await screen.findByRole("button", { name: "Stop the test audio" })).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Edit Speak EN" }));
      expect(screen.getByRole("button", { name: "Stop the test audio" })).toBeInTheDocument(); // opening the form keeps it
      fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
      expect(await screen.findByRole("button", { name: "Play the test audio" })).toBeInTheDocument();
    });

    it("S-e: a late blob from a superseded Play never starts", async () => {
      const held: Record<string, (r: Response) => void> = {};
      vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          const url = String(input);
          if (url === "/api/wyoming") return json(overview());
          if (url === "/api/tts/models") return json({ models: [PARADEE], sample: { en: "Hello", ar: "" } });
          if (url === "/api/tts/sample") {
            const voice = JSON.parse(String(init?.body)).voice as string;
            return new Promise<Response>((res) => (held[voice] = res)); // ignores the abort on purpose
          }
          return json({ error: "nf" }, 404);
        }),
      );
      render(<HomeAssistantCard />);
      fireEvent.click(await screen.findByRole("button", { name: /Speak · English/ }));
      fireEvent.click(screen.getByRole("button", { name: "Play a sample of Heart" }));
      await waitFor(() => expect(held.af_heart).toBeDefined());
      fireEvent.click(screen.getByRole("button", { name: "Play a sample of Puck" }));
      await waitFor(() => expect(held.am_puck).toBeDefined());
      await act(async () => {
        held.af_heart(new Response("RIFF-heart", { status: 200, headers: { "Content-Type": "audio/wav" } }));
      });
      expect(created).toEqual([]);
      expect(play).not.toHaveBeenCalled();
      expect(screen.queryByRole("button", { name: "Stop the Heart sample" })).toBeNull();
      expect(screen.getByRole("button", { name: "Stop loading the Puck sample" })).toBeInTheDocument();
      await act(async () => {
        held.am_puck(new Response("RIFF-puck", { status: 200, headers: { "Content-Type": "audio/wav" } }));
      });
      expect(await screen.findByRole("button", { name: "Stop the Puck sample" })).toBeInTheDocument();
      expect(created).toHaveLength(1);
      expect(play).toHaveBeenCalledTimes(1);
    });

    it("S6: a test audio that can't play says why on the test line", async () => {
      play.mockImplementation(() => Promise.reject(new Error("The audio couldn't be played.")));
      mockApi({
        "GET /api/wyoming": () => json(overview({ listeners: [speak()] })),
        "GET /api/tts/models": noVoices,
        "POST /api/wyoming/listeners/t1/test": ttsTest,
      });
      render(<HomeAssistantCard />);
      fireEvent.click(await screen.findByRole("button", { name: "Test" }));
      fireEvent.click(await screen.findByRole("button", { name: "Play the test audio" }));
      expect(await screen.findByRole("alert")).toHaveTextContent("The audio couldn't be played.");
    });
  });

  it("S-b: after a successful Allow any the strip is gone and focus goes to that listener's Edit", async () => {
    const refused = listener({ state: "error", reason: "needs_allowlist", allow: [], last_denied: { at: "2026-10-30T10:00:00Z", peer: "192.168.1.60" } });
    mockApi({
      "GET /api/wyoming": () => json(overview({ bind: "192.168.1.50", listeners: [refused] })),
      "GET /api/tts/models": noVoices,
      "PATCH /api/wyoming/listeners/l1": () => json(listener({ allow: [], allow_any: true })),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Allow any address…" }));
    fireEvent.click(screen.getByRole("button", { name: "Allow any address" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(screen.queryByRole("button", { name: "Allow any address…" })).toBeNull();
    await waitFor(() => expect(screen.getByRole("button", { name: "Edit Assist EN" })).toHaveFocus());
  });

  it("S5: helper and validation codes read as plain sentences, never the code", () => {
    for (const c of ["env_symlink", "docker_missing", "compose_failed", "bad_ports", "bad_request", "invalid_bind", "invalid_mode"]) {
      const t = netErrorText(c, null, "raw helper text");
      expect(t).not.toBe("raw helper text");
      expect(t).not.toContain(c);
      expect(t).toMatch(/\.$/);
    }
  });
});

describe("#69 live updates: the Home Assistant card", () => {
  const twoListeners = () => overview({ listeners: [listener(), listener({ id: "l2", name: "Assist AR", port: 10312, language: "ar", model: "large-v3" })] });

  it("a wyoming change re-reads the listeners and shows the new one (no 5 s poll)", async () => {
    let ov = overview({ listeners: [listener()] });
    mockApi({ "GET /api/wyoming": () => json(ov), "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }) });
    render(<HomeAssistantCard active />);
    await screen.findByRole("button", { name: "Edit Assist EN" });
    expect(screen.queryByText("Assist AR")).toBeNull();
    ov = twoListeners();
    emitChange("wyoming");
    expect(await screen.findByRole("button", { name: "Edit Assist AR" })).toBeInTheDocument();
  });

  it("the owner's case: a voices change re-reads the voices (downloaded on another device)", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [speak()] })), "GET /api/tts/models": () => json({ models: [PARADEE], sample: { en: "", ar: "" } }) });
    render(<HomeAssistantCard active />);
    await screen.findByRole("button", { name: "Edit Speak EN" });
    const n = calls.filter((c) => c.url === "/api/tts/models").length;
    emitChange("voices");
    await waitFor(() => expect(calls.filter((c) => c.url === "/api/tts/models").length).toBe(n + 1));
  });

  it("69a: a dirty listener form keeps your edits and names what changed; Reload shows theirs; removed → Close", async () => {
    let ov = overview({ listeners: [listener()] });
    mockApi({ "GET /api/wyoming": () => json(ov), "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }) });
    render(<HomeAssistantCard active />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist EN" }));
    let form = screen.getByRole("form", { name: "Edit listener" });
    fireEvent.change(within(form).getByRole("textbox", { name: /^Name/ }), { target: { value: "Kitchen" } });
    ov = overview({ listeners: [listener({ port: 10311 })] });
    emitChange("wyoming");
    const note = await screen.findByText(/Port has a new value\. Your edits are kept\./);
    expect(note.closest("[role=status]")).toBeInTheDocument();
    expect(within(form).getByRole("textbox", { name: /^Name/ })).toHaveValue("Kitchen");
    fireEvent.click(screen.getByRole("button", { name: /^Reload this listener/ }));
    form = await screen.findByRole("form", { name: "Edit listener" });
    await waitFor(() => expect(within(form).getByRole("textbox", { name: /^Name/ })).toHaveValue("Assist EN"));
    expect(within(form).getByText("Reloaded · new values shown")).toBeInTheDocument();
    // Removed elsewhere while the form is open (and dirty): amber note, Save off, Close closes it.
    fireEvent.change(within(form).getByRole("textbox", { name: /^Name/ }), { target: { value: "Kitchen" } });
    ov = overview({ listeners: [] });
    emitChange("wyoming");
    expect(await screen.findByText(/This listener was removed, so it can't be saved\./)).toBeInTheDocument();
    expect(within(form).getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Close the form" }));
    await waitFor(() => expect(screen.queryByRole("form", { name: "Edit listener" })).toBeNull());
  });

  it("69a: a clean listener form takes the new values silently (no note)", async () => {
    let ov = overview({ listeners: [listener()] });
    mockApi({ "GET /api/wyoming": () => json(ov), "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }) });
    render(<HomeAssistantCard active />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist EN" }));
    ov = overview({ listeners: [listener({ name: "Assist EN 2" })] });
    emitChange("wyoming");
    await waitFor(() => expect(within(screen.getByRole("form", { name: "Edit listener" })).getByRole("textbox", { name: /^Name/ })).toHaveValue("Assist EN 2"));
    expect(screen.queryByText(/Changed elsewhere/)).toBeNull();
  });
});

describe("#69 live updates: the Voices group", () => {
  it("a voices change re-reads the list: a voice downloaded elsewhere turns installed", async () => {
    let row: VoiceModelRow = { ...PARADEE, state: "absent" };
    mockApi({ "GET /api/tts/models": () => json({ models: [row], sample: { en: "", ar: "" } }) });
    render(<VoicesCard />);
    expect(await screen.findByRole("button", { name: "Download · 8.46 MB" })).toBeInTheDocument();
    row = { ...PARADEE };
    emitChange("voices");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Download · 8.46 MB" })).toBeNull());
    expect(screen.getByRole("button", { name: "Remove Paradee from disk" })).toBeInTheDocument();
  });
});

describe("#69 review W1: Home Assistant", () => {
  it("an event during a listener write is read once the write settles (no second event)", async () => {
    let release!: () => void;
    let ov = overview({ listeners: [listener()] });
    mockApi({
      "GET /api/wyoming": () => json(ov),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      "POST /api/wyoming/listeners/l1/stop": () => new Promise<Response>((r) => (release = () => r(json(listener({ enabled: false, state: "off" }))))),
    });
    render(<HomeAssistantCard active />);
    fireEvent.click(await screen.findByRole("checkbox", { name: "Assist EN on" }));
    const gets = () => calls.filter((c) => c.method === "GET" && c.url === "/api/wyoming").length;
    const n = gets();
    ov = overview({ listeners: [listener({ enabled: false, state: "off" }), listener({ id: "l2", name: "Assist AR", port: 10312, language: "ar" })] });
    emitChange("wyoming");
    await new Promise((r) => setTimeout(r, 700));
    expect(gets()).toBe(n);
    await act(async () => { release(); });
    expect(await screen.findByRole("button", { name: "Edit Assist AR" })).toBeInTheDocument();
    expect(gets()).toBe(n + 1);
  });
});

describe("#70 S2 audio level tag on speech-to-text Recent rows", () => {
  const base = { at: "2026-11-08T10:02:11Z", peer: "192.168.1.60", audio_sec: 2.1, language: "en", engine: "whisper", model: "turbo", worker: null, fallback_from: null, latency_ms: 380, outcome: "ok", chars: 5, heard: "hello", gpu: null };
  const lv = (o: Record<string, unknown>) => ({ in_dbfs: -41, peak_dbfs: -18, noise_dbfs: -55, snr_db: 14, gain_db: 14, denoise_db: 0, reason: "boost", limited: false, ...o });
  async function rowFor(level: WyRecentStt["level"]) {
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [listener({ recent: [{ ...base, level }] })] })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Details for Assist EN" }));
    await screen.findByText("“hello”");
    return document.querySelector(".ha-lv") as HTMLElement | null;
  }
  it("quiet input with boost shows the gain and a full-number tooltip (announced once)", async () => {
    const t = await rowFor(lv({}));
    expect(t).not.toBeNull();
    expect(t!.textContent).toContain("quiet input · +14 dB");
    expect(t!.title).toBe("in −41 dBFS · peak −18 · SNR 14 dB · +14 dB");
    expect(t!.querySelector(".ha-sr")).toBeNull();                 // the tooltip is the one place the numbers live
  });
  it("a boost on input above −35 dBFS reads level ok", async () => {
    const t = await rowFor(lv({ in_dbfs: -30, gain_db: 4 }));
    expect(t!.firstChild!.textContent).toBe("level ok");
  });
  it("reason ok reads level ok", async () => {
    const t = await rowFor(lv({ in_dbfs: -22, gain_db: 0, reason: "ok" }));
    expect(t!.firstChild!.textContent).toBe("level ok");
  });
  it("too quiet", async () => {
    const t = await rowFor(lv({ in_dbfs: -62, reason: "too_quiet", gain_db: null }));
    expect(t!.firstChild!.textContent).toBe("too quiet to hear");
  });
  it.each([
    ["low_snr", "noisy room"], ["short", "too short"], ["steady", "no speech heard"], ["not_speech", "no speech heard"],
  ])("reason %s reads %s", async (reason, text) => {
    const t = await rowFor(lv({ in_dbfs: -62, reason, gain_db: 0 }));
    expect(t!.firstChild!.textContent).toBe(text);
  });
  it("too quiet is only for a low level", async () => {
    expect((await rowFor(lv({ reason: "too_quiet", gain_db: 0 })))!.textContent).toBe("too quiet to hear");
  });
  it("a boosted clip whose text Whisper's no-speech check removed reads no speech heard", async () => {
    const t = await rowFor(lv({ dropped: "no_speech" }));
    expect(t!.firstChild!.textContent).toBe("no speech heard");
  });
  it("no tag when the step failed", async () => {
    expect(await rowFor(lv({ reason: "error" }))).toBeNull();
  });
  it("appends noise reduced when denoise_db > 0", async () => {
    const t = await rowFor(lv({ denoise_db: 6.4 }));
    expect(t!.firstChild!.textContent).toBe("quiet input · +14 dB · noise reduced");
  });
  it("a muted boost off tag while the boost was off; no tag without a level", async () => {
    const t = await rowFor(lv({ reason: "off" }));
    expect(t!.textContent).toBe("boost off");
    expect(t!.className).toContain("ha-lv-off");
    cleanup();
    expect(await rowFor(undefined)).toBeNull();
  });
});

describe("far-field boost switch (clean-up batch)", () => {
  const route = (enhance: boolean, extra: Record<string, Handler> = {}) =>
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [listener()], farfield: { enhance, from: "default" } })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
      ...extra,
    });

  it("shows the effective value and writes wyoming_enhance", async () => {
    route(true, { "PUT /api/settings": () => json({}) });
    render(<HomeAssistantCard />);
    const sw = await screen.findByRole("switch", { name: /Hear quiet commands from across the room/ });
    expect(sw).toHaveAttribute("aria-checked", "true");
    fireEvent.click(sw);
    await waitFor(() => expect(screen.getByRole("switch", { name: /Hear quiet commands/ })).toHaveAttribute("aria-checked", "false"));
    expect(calls.find((c) => c.method === "PUT" && c.url === "/api/settings")?.body).toEqual({ wyoming_enhance: false });
    expect(screen.getByText(/quiet commands from across the room may be thrown away/)).toBeInTheDocument();
  });

  it("off from the env default shows off and can be turned on", async () => {
    route(false, { "PUT /api/settings": () => json({}) });
    render(<HomeAssistantCard />);
    const sw = await screen.findByRole("switch", { name: /Hear quiet commands/ });
    expect(sw).toHaveAttribute("aria-checked", "false");
    fireEvent.click(sw);
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ wyoming_enhance: true }));
  });

  it("puts the switch back and says why when the write fails", async () => {
    route(true, { "PUT /api/settings": () => json({ error: "boom", detail: "boom" }, 500) });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("switch", { name: /Hear quiet commands/ }));
    expect(await screen.findByText(/Couldn't change it/)).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: /Hear quiet commands/ })).toHaveAttribute("aria-checked", "true");
  });

  it("is not shown by an older backend (no farfield) or with no speech-to-text listener", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [listener()] })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
    });
    const { unmount } = render(<HomeAssistantCard />);
    await screen.findByText("Assist EN");
    expect(screen.queryByRole("switch", { name: /Hear quiet commands/ })).toBeNull();
    unmount();
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [speak()], farfield: { enhance: true, from: "default" } })),
      "GET /api/tts/models": () => json({ models: [], sample: { en: "", ar: "" } }),
    });
    render(<HomeAssistantCard />);
    await screen.findByText("Speak EN");
    expect(screen.queryByRole("switch", { name: /Hear quiet commands/ })).toBeNull();
  });
});
