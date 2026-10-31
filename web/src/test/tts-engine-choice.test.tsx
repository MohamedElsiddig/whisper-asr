/**
 * #65 (approved 2026-10-30): text-to-speech engine choice in the Home Assistant listener form (DR-1 console
 * follow-up). 65a engine cards · 65b voices filtered by engine + language · 65c not downloaded / downloading ·
 * 65d the Speak EN (LFM3) preset · 65e LFM3 rows name their GPU worker. Every request is a fake.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { VoiceModelRow, WyListener, WyOverview } from "../api/types";
import { HomeAssistantCard } from "../components/HomeAssistant";
import { VoiceModelsGroup } from "../components/VoiceModels";
import { engineSub, languageDefault, languagesTag, ttsDefaultEngine, voicesFor } from "../lib/wyoming";

const PRESETS: WyOverview["presets"] = [
  { key: "assist_en", type: "stt", name: "Assist EN", port: 10310, language: "en", engine: "whisper", model: "turbo", voice: null, available: true, reason: null },
  { key: "assist_ar", type: "stt", name: "Assist AR", port: 10312, language: "ar", engine: "whisper", model: "large-v3", voice: null, available: true, reason: null },
  { key: "speak_en", type: "tts", name: "Speak EN", port: 10314, language: "en", engine: "paradee", model: "paradee-8m-v1.2", voice: "af_heart", available: true, reason: null },
  { key: "speak_en_lfm3", type: "tts", name: "Speak EN (LFM3)", port: 10315, language: "en", engine: "lfm3", model: "lfm3-audio-2b-q8", voice: "en_female", available: true, reason: null },
  { key: "speak_ar", type: "tts", name: "Speak AR", port: 10316, language: "ar", engine: "lfm3", model: "lfm3-audio-2b-q8", voice: "ar_female", available: true, reason: null },
];

const LFM3_ON = { available: true, worker_id: "w-gpu", model_present: true, loaded: false, vram_mb: 3300, reason: null };
const LFM3_OFF = { available: false, worker_id: null, model_present: false, loaded: false, vram_mb: 3300, reason: "not_supported" };
const overview = (o: Partial<WyOverview> = {}, lfm3: typeof LFM3_ON | typeof LFM3_OFF = LFM3_ON): WyOverview => ({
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
  engines: { tts: { paradee: { available: true, model_present: true, companion_up: true, loaded: true }, lfm3 } },
  ...o,
});

const speak = (o: Partial<WyListener> = {}): WyListener => ({
  id: "t2", type: "tts", name: "Speak EN (LFM3)", enabled: true, port: 10315, language: "en", engine: "lfm3", model: "lfm3-audio-2b-q8",
  worker_id: null, fallback_model: null, voice: "en_female", allow: ["192.168.1.60"], allow_any: false, keep_in_history: false,
  vocabulary: false, state: "listening", reason: null, recent: [], engine_state: { ready: true, reason: null }, denied: 0, last_denied: null, ...o,
});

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
const LFM3: VoiceModelRow = {
  ...PARADEE, id: "lfm3-audio-2b-q8", engine: "lfm3", label: "LFM3-Audio 2B", languages: ["ar", "en"], runs_on: "gpu", host: "gpu-laptop",
  size_bytes: 2417083104, vram_mb: 3300, licence: "LFM Open License v1.0", revision: null,
  voices: [
    { name: "ar_female", label: "Arabic — female", languages: ["ar"], default: true },
    { name: "ar_male", label: "Arabic — male", languages: ["ar"], default: false },
    { name: "en_female", label: "English — female", languages: ["en"], default: false },
    { name: "en_male", label: "English — male", languages: ["en"], default: false },
  ],
};
const LFM3_UNAVAILABLE: VoiceModelRow = { ...LFM3, host: null, state: "unavailable", reason: "not_supported", engine_state: { ready: false, reason: "not_supported" } };
const SAMPLE = { en: "Hello, I'm your Home Assistant voice. The kitchen light is on.", ar: "مرحبًا" };
const WORKERS = [
  { id: "w-mac", name: "This Mac", is_default: true, enabled: true },
  { id: "w-gpu", name: "gpu-laptop", is_default: false, enabled: true },
];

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
      const h = routes[`${method} ${url.split("?")[0]}`];
      if (!h) return json({ error: "not found", detail: "not found" }, 404);
      return h(body, url);
    }),
  );
}
const linux = (models: VoiceModelRow[] = [PARADEE, LFM3], o: Partial<WyOverview> = {}) => ({
  "GET /api/wyoming": () => json(overview(o)),
  "GET /api/tts/models": () => json({ models, sample: SAMPLE }),
  "POST /api/wyoming/listeners": (b: any) => json(speak({ ...b, id: "new" }), 201),
  "PATCH /api/wyoming/listeners/t2": (b: any) => json(speak(b)),
});

async function openPreset(name: RegExp | string) {
  render(<HomeAssistantCard />);
  fireEvent.click(await screen.findByRole("button", { name }));
  const form = screen.getByRole("form", { name: /listener/ });
  await within(form).findByRole("radiogroup", { name: /Default voice/ });
  return form;
}
const engineGroup = (form: HTMLElement) => within(form).getByRole("radiogroup", { name: "Engine" });
const voiceGroup = (form: HTMLElement) => within(form).getByRole("radiogroup", { name: /Default voice/ });
const posted = () => calls.find((c) => c.method === "POST" && c.url === "/api/wyoming/listeners")?.body;

beforeEach(() => {
  act(() => setStateForTests({ workers: WORKERS as never }));
  window.location.hash = "#/system?tab=connections";
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("lib (65a/65b)", () => {
  it("English defaults to Paradee, Arabic to LFM3-Audio", () => {
    expect(ttsDefaultEngine("en")).toBe("paradee");
    expect(ttsDefaultEngine("ar")).toBe("lfm3");
  });
  it("filters voices by language and picks the language default the API's way", () => {
    expect(voicesFor(LFM3, "en").map((v) => v.name)).toEqual(["en_female", "en_male"]);
    expect(voicesFor(LFM3, "ar").map((v) => v.name)).toEqual(["ar_female", "ar_male"]);
    expect(voicesFor(PARADEE, "en")).toHaveLength(4);
    expect(languageDefault(LFM3, "en")).toBe("en_female"); // not flagged default: the language's first voice
    expect(languageDefault(LFM3, "ar")).toBe("ar_female");
    expect(languageDefault(PARADEE, "en")).toBe("af_heart");
    expect(languageDefault(null, "en")).toBeNull();
  });
  it("labels a voice model's languages from its list", () => {
    expect(languagesTag(["en"])).toBe("English only");
    expect(languagesTag(["ar"])).toBe("Arabic only");
    expect(languagesTag(["ar", "en"])).toBe("Arabic and English");
  });
  it("65e: an LFM3-Audio row names its GPU worker; Paradee is unchanged", () => {
    const wn = () => "x";
    expect(engineSub(speak({ voice: "ar_female" }), wn, "gpu-laptop")).toBe("voice: Female · GPU · gpu-laptop");
    expect(engineSub(speak(), wn, null)).toBe("voice: Female · GPU");
    expect(engineSub(speak({ engine: "paradee", voice: "af_heart" }), wn)).toBe("voice: Heart · CPU");
  });
});

describe("65a/65b: engine choice and filtered voices", () => {
  it("the Speak EN (LFM3) preset opens on LFM3-Audio + Female and posts engine lfm3 + voice en_female", async () => {
    mockApi(linux());
    const form = await openPreset("Speak · English · LFM3-Audio (Female) :10315");
    const eng = engineGroup(form);
    expect(within(eng).getByRole("radio", { name: /LFM3-Audio/ })).toBeChecked();
    expect(within(eng).getByRole("radio", { name: /Paradee/ })).not.toBeChecked();
    expect(within(eng).getByText("About 15× faster · uses no GPU memory")).toBeInTheDocument();
    expect(within(eng).getByText("Uses about 3.3 GB of gpu-laptop's GPU, shared with Whisper")).toBeInTheDocument();
    expect(form.querySelector(".tts-eng")!.textContent).toMatch(/^LFM3-Audio · on gpu-laptop's GPU/);
    const vs = voiceGroup(form);
    expect(within(vs).getAllByRole("radio").map((r) => r.closest("label")!.querySelector("b")!.textContent)).toEqual(["Femaledefault", "Male"]);
    expect(within(vs).getByRole("radio", { name: /Female/ })).toBeChecked();
    expect(within(form).getByText(/made on gpu-laptop, nothing is sent out/)).toBeInTheDocument();
    expect(within(form).getByRole("button", { name: "Open Workers & models" })).toBeInTheDocument();
    fireEvent.change(within(form).getByLabelText("Add an address"), { target: { value: "192.168.1.60" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    await waitFor(() => expect(posted()).toBeTruthy());
    expect(posted()).toEqual({ type: "tts", name: "Speak EN (LFM3)", port: 10315, language: "en", engine: "lfm3", allow: ["192.168.1.60"], allow_any: false, voice: "en_female" });
  });

  it("English Paradee lists its four voices; the engine status line shows the CPU and size", async () => {
    mockApi(linux());
    const form = await openPreset("Speak · English · Paradee (Heart) :10314");
    expect(within(engineGroup(form)).getByRole("radio", { name: /Paradee/ })).toBeChecked();
    expect(within(voiceGroup(form)).getAllByRole("radio")).toHaveLength(4);
    expect(within(voiceGroup(form)).getByRole("radio", { name: /Heart/ })).toBeChecked();
    expect(form.querySelector(".tts-eng")!.textContent).toMatch(/^Paradee · this machine's CPU · 8\.46 MB/);
    expect(within(form).getByText(/made on this machine, nothing is sent out/)).toBeInTheDocument();
  });

  it("switching the engine resets the voice to the new engine's default for the language", async () => {
    mockApi(linux());
    const form = await openPreset("Speak · English · Paradee (Heart) :10314");
    fireEvent.click(within(voiceGroup(form)).getByRole("radio", { name: /Fable/ }));
    fireEvent.click(within(engineGroup(form)).getByRole("radio", { name: /LFM3-Audio/ }));
    expect(within(voiceGroup(form)).getAllByRole("radio")).toHaveLength(2);
    expect(within(voiceGroup(form)).getByRole("radio", { name: /Female/ })).toBeChecked();
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    await waitFor(() => expect(posted()).toBeTruthy());
    expect(posted()).toMatchObject({ engine: "lfm3", voice: "en_female", language: "en" });
  });

  it("the Arabic form keeps one engine (read-only line in GPU memory) and lists the 2 Arabic voices", async () => {
    mockApi(linux());
    const form = await openPreset("Speak · Arabic · LFM3-Audio (Female) :10316");
    expect(within(form).queryByRole("radiogroup", { name: "Engine" })).toBeNull();
    const line = form.querySelector(".tts-eng")!.textContent!;
    expect(line).toMatch(/^LFM3-Audio · Arabic · gpu-laptop's GPU · about 3\.3 GB/);
    expect(line).not.toMatch(/2417/);
    const vs = voiceGroup(form);
    expect(within(vs).getAllByRole("radio")).toHaveLength(2);
    expect(within(vs).getByText("ar_female")).toBeInTheDocument();
    expect(within(vs).queryByText("en_female")).toBeNull();
    expect(within(form).getByText(/Home Assistant can pick another of the 2/)).toBeInTheDocument();
  });

  it("en → ar → en goes back to Paradee (owner Q2) and resets the voice each time", async () => {
    mockApi(linux());
    const form = await openPreset("Speak · English · LFM3-Audio (Female) :10315");
    fireEvent.click(within(voiceGroup(form)).getByRole("radio", { name: /Male/ }));
    fireEvent.click(within(form).getByRole("button", { name: "Arabic" }));
    expect(within(voiceGroup(form)).getByRole("radio", { name: /Female/ })).toBeChecked();
    expect(within(voiceGroup(form)).getByText("ar_female")).toBeInTheDocument();
    fireEvent.click(within(form).getByRole("button", { name: "English" }));
    expect(within(engineGroup(form)).getByRole("radio", { name: /Paradee/ })).toBeChecked();
    expect(within(voiceGroup(form)).getAllByRole("radio")).toHaveLength(4);
    expect(within(voiceGroup(form)).getByRole("radio", { name: /Heart/ })).toBeChecked();
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    await waitFor(() => expect(posted()).toBeTruthy());
    expect(posted()).toMatchObject({ language: "en", engine: "paradee", voice: "af_heart" });
  });

  it("editing an English LFM3 row selects LFM3 + en_female; a new engine PATCHes engine and an explicit voice", async () => {
    mockApi(linux([PARADEE, LFM3], { listeners: [speak()] }));
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: /Edit Speak EN \(LFM3\)/ }));
    const form = screen.getByRole("form", { name: "Edit listener" });
    await within(form).findByRole("radiogroup", { name: /Default voice/ });
    expect(within(engineGroup(form)).getByRole("radio", { name: /LFM3-Audio/ })).toBeChecked();
    expect(within(voiceGroup(form)).getByRole("radio", { name: /Female/ })).toBeChecked();
    fireEvent.click(within(engineGroup(form)).getByRole("radio", { name: /Paradee/ }));
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ engine: "paradee", voice: "af_heart" });
  });

  it("editing: a language change sends the engine and the voice with it; an untouched save sends nothing", async () => {
    mockApi(linux([PARADEE, LFM3], { listeners: [speak({ voice: null })] }));
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: /Edit Speak EN \(LFM3\)/ }));
    let form = screen.getByRole("form", { name: "Edit listener" });
    await within(form).findByRole("radiogroup", { name: /Default voice/ });
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("form", { name: "Edit listener" })).toBeNull());
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);
    fireEvent.click(await screen.findByRole("button", { name: /Edit Speak EN \(LFM3\)/ }));
    form = screen.getByRole("form", { name: "Edit listener" });
    await within(form).findByRole("radiogroup", { name: /Default voice/ });
    fireEvent.click(within(form).getByRole("button", { name: "Arabic" }));
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ language: "ar", engine: "lfm3", voice: "ar_female" });
  });

  it("this Mac: the LFM3-Audio card is greyed with its reason (owner Q1), Paradee stays chosen", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ platform: "darwin" }, LFM3_OFF)),
      "GET /api/tts/models": () => json({ models: [PARADEE, LFM3_UNAVAILABLE], sample: SAMPLE }),
    });
    render(<HomeAssistantCard />);
    expect(await screen.findByRole("button", { name: "Speak · English · Paradee (Heart) :10314" })).toBeInTheDocument();
    // 65d: the LFM3 presets stay hidden where LFM3 isn't available
    expect(screen.queryByRole("button", { name: /LFM3-Audio/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Speak · English · Paradee (Heart) :10314" }));
    const form = screen.getByRole("form", { name: "New listener" });
    const lfm = within(engineGroup(form)).getByRole("radio", { name: /LFM3-Audio/ });
    expect(lfm).toBeDisabled();
    expect(lfm.closest("label")).toHaveTextContent("Runs on the Linux GPU worker — not available here");
    expect(within(engineGroup(form)).getByRole("radio", { name: /Paradee/ })).toBeChecked();
  });

  it("the engine cards are one native radio group (arrow keys move between them)", async () => {
    mockApi(linux());
    const form = await openPreset("Speak · English · Paradee (Heart) :10314");
    const radios = within(engineGroup(form)).getAllByRole("radio");
    expect(radios).toHaveLength(2);
    expect(new Set(radios.map((r) => r.getAttribute("name"))).size).toBe(1);
    expect(radios[0].getAttribute("name")).not.toBe(within(voiceGroup(form)).getAllByRole("radio")[0].getAttribute("name"));
  });
});

describe("65c: LFM3-Audio not downloaded / downloading", () => {
  it("absent: still selectable, amber Not downloaded yet, Download in Voices only opens Voices (never downloads)", async () => {
    mockApi(linux([PARADEE, { ...LFM3, state: "absent", engine_state: { ready: false, reason: "model_missing" } }]));
    const form = await openPreset("Speak · English · LFM3-Audio (Female) :10315");
    const lfm = within(engineGroup(form)).getByRole("radio", { name: /LFM3-Audio/ });
    expect(lfm).toBeEnabled();
    expect(lfm).toBeChecked();
    expect(within(engineGroup(form)).getByText("Not downloaded yet")).toHaveClass("amb");
    expect(within(form).getByText("Nothing downloads by itself. You can save now; it speaks once LFM3-Audio is downloaded.")).toBeInTheDocument();
    expect(within(form).getByRole("button", { name: "Play a sample of Female" })).toBeDisabled();
    fireEvent.click(within(form).getByRole("button", { name: "Download in Voices" }));
    expect(window.location.hash).toBe("#/system?tab=workers");
    expect(calls.some((c) => c.method !== "GET")).toBe(false);
    expect(calls.some((c) => /download/.test(c.url))).toBe(false);
  });

  it("downloading: Downloading · N % on the card and the status dot, Arabic shows the same button", async () => {
    const dl = { ...LFM3, state: "downloading" as const, download: { status: "running", bytes: 991000000, total: 2417083104, error: null, started_at: null, finished_at: null } };
    mockApi(linux([PARADEE, dl]));
    let form = await openPreset("Speak · English · LFM3-Audio (Female) :10315");
    expect(within(engineGroup(form)).getByText("Downloading · 41 %")).toBeInTheDocument();
    expect(form.querySelector(".tts-eng .wsdot")!.textContent).toBe("downloading · 41 %");
    expect(within(form).getByText("Downloading on gpu-laptop. You can save now; it speaks once the download finishes.")).toBeInTheDocument();
    fireEvent.click(within(form).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("form", { name: "New listener" })).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "Speak · Arabic · LFM3-Audio (Female) :10316" }));
    form = screen.getByRole("form", { name: "New listener" });
    expect(within(form).getByRole("button", { name: "Download in Voices" })).toBeInTheDocument();
  });

  it("Paradee chosen: the LFM3 card still says it isn't downloaded, the button stays Open Workers & models", async () => {
    mockApi(linux([PARADEE, { ...LFM3, state: "absent" }]));
    const form = await openPreset("Speak · English · Paradee (Heart) :10314");
    expect(within(engineGroup(form)).getByText("Not downloaded yet")).toBeInTheDocument();
    expect(within(form).getByRole("button", { name: "Open Workers & models" })).toBeInTheDocument();
    expect(within(form).queryByText(/Nothing downloads by itself/)).toBeNull();
  });
});

describe("65d/65e: presets strip and rows", () => {
  it("Speak EN (LFM3) sits between Speak EN and Speak AR, in the API order", async () => {
    mockApi(linux());
    render(<HomeAssistantCard />);
    await screen.findByText("No listeners yet");
    const pres = screen.getAllByRole("button", { name: /:\d{5}$/ }).map((b) => b.textContent);
    expect(pres.slice(2)).toEqual(["Speak · English · Paradee (Heart) :10314", "Speak · English · LFM3-Audio (Female) :10315", "Speak · Arabic · LFM3-Audio (Female) :10316"]);
  });

  it("an LFM3-Audio row names its GPU worker", async () => {
    mockApi(linux([PARADEE, LFM3], { listeners: [speak(), speak({ id: "t3", name: "Speak AR", port: 10316, language: "ar", voice: "ar_female" })] }));
    render(<HomeAssistantCard />);
    await screen.findByText("Speak AR");
    const cells = [...document.querySelectorAll("table.ha-lt td[data-l='Engine'] small")].map((s) => s.textContent);
    expect(cells).toEqual(["voice: Female · GPU · gpu-laptop", "voice: Female · GPU · gpu-laptop"]);
  });

  it("Voices: the LFM3 row's language tag comes from its languages", async () => {
    mockApi({ "GET /api/tts/models": () => json({ models: [PARADEE, LFM3], sample: SAMPLE }) });
    render(<VoiceModelsGroup />);
    expect(await screen.findByText("Arabic and English")).toBeInTheDocument();
    expect(screen.getByText("English only")).toBeInTheDocument();
  });
});
