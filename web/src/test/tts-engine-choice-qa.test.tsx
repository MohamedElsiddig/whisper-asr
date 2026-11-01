/**
 * #65 independent QA (qa-engineer, 2026-10-30): paths the build tests don't cover. Kind switches, the Mac editing an
 * English LFM3-Audio row, en → ar → en while editing, voices that failed to load, a stored voice the language can't
 * speak, and a server 422. Every request is a fake.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { VoiceModelRow, WyListener, WyOverview } from "../api/types";
import { HomeAssistantCard } from "../components/HomeAssistant";
import { languageDefault, voicesFor } from "../lib/wyoming";

const PRESETS: WyOverview["presets"] = [
  { key: "assist_en", type: "stt", name: "Assist EN", port: 10310, language: "en", engine: "whisper", model: "turbo", voice: null, available: true, reason: null },
  { key: "speak_en", type: "tts", name: "Speak EN", port: 10314, language: "en", engine: "paradee", model: "paradee-8m-v1.2", voice: "af_heart", available: true, reason: null },
  { key: "speak_en_lfm3", type: "tts", name: "Speak EN (LFM3)", port: 10315, language: "en", engine: "lfm3", model: "lfm3-audio-2b-q8", voice: "en_female", available: true, reason: null },
];
const LFM3_ON = { available: true, worker_id: "w-gpu", model_present: true, loaded: false, vram_mb: 3300, reason: null };
const LFM3_OFF = { available: false, worker_id: null, model_present: false, loaded: false, vram_mb: 3300, reason: "not_supported" };
const overview = (o: Partial<WyOverview> = {}, lfm3: typeof LFM3_ON | typeof LFM3_OFF = LFM3_ON): WyOverview => ({
  bind: "127.0.0.1", ports: { from: 10310, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [],
  limits: { max_listeners: 8 }, reserved_ports: [1234, 9000, 9001, 10320, 10400], presets: PRESETS, listeners: [],
  engines: { tts: { paradee: { available: true, model_present: true, companion_up: true, loaded: true }, supertonic: { available: true, model_present: true, companion_up: true, supported: true, loaded: false }, lfm3 } },
  ...o,
});
const speak = (o: Partial<WyListener> = {}): WyListener => ({
  id: "t2", type: "tts", name: "Speak EN (LFM3)", enabled: true, port: 10315, language: "en", engine: "lfm3", model: "lfm3-audio-2b-q8",
  worker_id: null, fallback_model: null, voice: "en_female", allow: ["192.168.1.60"], allow_any: false, keep_in_history: false,
  vocabulary: false, state: "listening", reason: null, recent: [], engine_state: { ready: true, reason: null }, denied: 0, last_denied: null, ...o,
});
const PARADEE: VoiceModelRow = {
  id: "paradee-8m-v1.2", engine: "paradee", label: "Paradee", languages: ["en"], runs_on: "cpu", host: "app", size_bytes: 8463946, vram_mb: 0,
  licence: "Apache-2.0", licence_url: null, repo: "r", revision: null,
  voices: [
    { name: "af_heart", label: "American English — female", languages: ["en"], default: true },
    { name: "am_puck", label: "American English — male", languages: ["en"], default: false },
    { name: "bm_fable", label: "British English — male", languages: ["en"], default: false },
    { name: "bf_isabella", label: "British English — female", languages: ["en"], default: false },
  ],
  state: "present", reason: null, download: null, used_by: [], engine_state: { ready: true, reason: null },
};
// Supertonic S3: LFM3-Audio is English-only; Arabic is Supertonic 3 (CPU, Female only).
const LFM3: VoiceModelRow = {
  ...PARADEE, id: "lfm3-audio-2b-q8", engine: "lfm3", label: "LFM3-Audio 2B", languages: ["en"], runs_on: "gpu", host: "gpu-laptop",
  size_bytes: 2417083104, vram_mb: 3300,
  voices: [
    { name: "en_female", label: "English — female", languages: ["en"], default: false },
    { name: "en_male", label: "English — male", languages: ["en"], default: false },
  ],
};
const SUPERTONIC: VoiceModelRow = {
  ...PARADEE, id: "supertonic-3", engine: "supertonic", label: "Supertonic 3", languages: ["ar"], size_bytes: 401215488,
  voices: [{ name: "ar_female", label: "Arabic — female", languages: ["ar"], default: true }],
};
const LFM3_UNAVAILABLE: VoiceModelRow = { ...LFM3, host: null, state: "unavailable", reason: "not_supported", engine_state: { ready: false, reason: "not_supported" } };
const SAMPLE = { en: "Hello.", ar: "مرحبًا" };
const WORKERS = [
  { id: "w-mac", name: "This Mac", is_default: true, enabled: true },
  { id: "w-gpu", name: "gpu-laptop", is_default: false, enabled: true },
];

type Handler = (body: any) => Response | Promise<Response>;
const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
let calls: { method: string; url: string; body: any }[] = [];
function mockApi(routes: Record<string, Handler>) {
  calls = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, url, body });
    const h = routes[`${method} ${url.split("?")[0]}`];
    return h ? h(body) : json({ error: "not found", detail: "not found" }, 404);
  }));
}
const routes = (models: VoiceModelRow[] | null, o: Partial<WyOverview> = {}, lfm3: typeof LFM3_ON | typeof LFM3_OFF = LFM3_ON): Record<string, Handler> => ({
  "GET /api/wyoming": () => json(overview(o, lfm3)),
  "GET /api/tts/models": () => (models ? json({ models, sample: SAMPLE }) : json({ error: "boom", detail: "boom" }, 500)),
  "POST /api/wyoming/listeners": (b) => json(speak({ ...b, id: "new" }), 201),
  "PATCH /api/wyoming/listeners/t2": (b) => json(speak(b)),
});
const engineGroup = (f: HTMLElement) => within(f).getByRole("radiogroup", { name: "Engine" });
const voiceGroup = (f: HTMLElement) => within(f).getByRole("radiogroup", { name: /Default voice/ });
const posted = () => calls.find((c) => c.method === "POST" && c.url === "/api/wyoming/listeners")?.body;
const patched = () => calls.find((c) => c.method === "PATCH")?.body;

async function newForm() {
  render(<HomeAssistantCard />);
  await screen.findByText("No listeners yet");
  fireEvent.click(screen.getAllByRole("button", { name: "Add listener" })[0]);
  return screen.getByRole("form", { name: "New listener" });
}
async function editForm(name = /Edit Speak EN \(LFM3\)/) {
  render(<HomeAssistantCard />);
  fireEvent.click(await screen.findByRole("button", { name }));
  const f = screen.getByRole("form", { name: "Edit listener" });
  await within(f).findByRole("radiogroup", { name: /Default voice/ });
  return f;
}

beforeEach(() => {
  act(() => setStateForTests({ workers: WORKERS as never }));
  window.location.hash = "#/system?tab=connections";
});
afterEach(() => vi.unstubAllGlobals());

describe("lib edge cases", () => {
  it("voicesFor / languageDefault: no row, no voices for the language, a voice without its own languages", () => {
    expect(voicesFor(null, "en")).toEqual([]);
    expect(languageDefault(undefined, "ar")).toBeNull();
    expect(languageDefault(PARADEE, "ar")).toBeNull();
    const row = { languages: ["en"], voices: [{ name: "x", label: "", languages: [], default: false }, { name: "y", label: "", default: false }] } as never;
    expect(voicesFor(row, "en").map((v) => v.name)).toEqual(["x", "y"]);
    expect(languageDefault(row, "en")).toBe("x");
  });
});

describe("kind switch (new form)", () => {
  it("Speech-to-text Arabic → Text-to-speech: Supertonic 3 read-only line, the one Arabic voice; POST engine supertonic", async () => {
    mockApi(routes([PARADEE, LFM3, SUPERTONIC]));
    const f = await newForm();
    fireEvent.click(within(f).getByRole("button", { name: "Arabic" }));
    fireEvent.click(within(f).getByRole("button", { name: "Text-to-speech" }));
    await within(f).findByRole("radiogroup", { name: /Default voice/ });
    expect(within(f).queryByRole("radiogroup", { name: "Engine" })).toBeNull();
    expect(f.querySelector(".tts-eng")!.textContent).toMatch(/^Supertonic 3 · this machine's processor · 401 MB/);
    expect(within(voiceGroup(f)).getAllByRole("radio")).toHaveLength(1);
    expect(within(voiceGroup(f)).getByText("ar_female")).toBeInTheDocument();
    fireEvent.change(within(f).getByPlaceholderText("Speak EN"), { target: { value: "Speak AR" } });
    fireEvent.click(within(f).getByRole("button", { name: "Add listener" }));
    await waitFor(() => expect(posted()).toBeTruthy());
    expect(posted()).toMatchObject({ type: "tts", language: "ar", engine: "supertonic" });
    expect([null, "ar_female"]).toContain(posted().voice);
  });

  it("English LFM3 → Speech-to-text → Text-to-speech goes back to the language default, Paradee", async () => {
    mockApi(routes([PARADEE, LFM3]));
    const f = await newForm();
    fireEvent.click(within(f).getByRole("button", { name: "Text-to-speech" }));
    await within(f).findByRole("radiogroup", { name: /Default voice/ });
    fireEvent.click(within(engineGroup(f)).getByRole("radio", { name: /LFM3-Audio/ }));
    fireEvent.click(within(f).getByRole("button", { name: "Speech-to-text" }));
    fireEvent.click(within(f).getByRole("button", { name: "Text-to-speech" }));
    expect(within(engineGroup(f)).getByRole("radio", { name: /Paradee/ })).toBeChecked();
    expect(within(voiceGroup(f)).getAllByRole("radio")).toHaveLength(4);
  });

  it("S3, this Mac: Arabic speech-to-text → Text-to-speech stays Arabic, on Supertonic 3 (it runs here too)", async () => {
    mockApi(routes([PARADEE, LFM3_UNAVAILABLE, SUPERTONIC], { platform: "darwin" }, LFM3_OFF));
    const f = await newForm();
    fireEvent.click(within(f).getByRole("button", { name: "Arabic" }));
    fireEvent.click(within(f).getByRole("button", { name: "Text-to-speech" }));
    await within(f).findByRole("radiogroup", { name: /Default voice/ });
    expect(within(f).getByRole("button", { name: "Arabic" })).toHaveAttribute("aria-pressed", "true");
    expect(within(f).getByRole("button", { name: "Arabic" })).toBeEnabled();
    expect(within(f).queryByRole("radiogroup", { name: "Engine" })).toBeNull();
    expect(f.querySelector(".tts-eng")!.textContent).toMatch(/^Supertonic 3/);
    fireEvent.click(within(f).getByRole("button", { name: "English" }));
    expect(within(engineGroup(f)).getByRole("radio", { name: /LFM3-Audio/ })).toBeDisabled(); // LFM3 stays greyed here
  });
});

describe("editing", () => {
  it("this Mac, an English LFM3 row: LFM3 stays shown with English voices; Paradee PATCHes engine + af_heart", async () => {
    mockApi(routes([PARADEE, LFM3_UNAVAILABLE], { platform: "darwin", listeners: [speak()] }, LFM3_OFF));
    const f = await editForm();
    const lfm = within(engineGroup(f)).getByRole("radio", { name: /LFM3-Audio/ });
    expect(lfm).toBeChecked();
    expect(lfm).toBeDisabled();
    expect(within(voiceGroup(f)).getAllByRole("radio")).toHaveLength(2);
    expect(within(voiceGroup(f)).queryByText("ar_female")).toBeNull();
    fireEvent.click(within(engineGroup(f)).getByRole("radio", { name: /Paradee/ }));
    expect(lfm).toBeDisabled(); // one way only here
    fireEvent.click(within(f).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(patched()).toBeTruthy());
    expect(patched()).toEqual({ engine: "paradee", voice: "af_heart" });
  });

  it("en_male → Arabic → English: back on Paradee, PATCH sends engine + af_heart (language unchanged, not sent)", async () => {
    mockApi(routes([PARADEE, LFM3], { listeners: [speak({ voice: "en_male" })] }));
    const f = await editForm();
    expect(within(voiceGroup(f)).getByRole("radio", { name: /Male/ })).toBeChecked();
    fireEvent.click(within(f).getByRole("button", { name: "Arabic" }));
    fireEvent.click(within(f).getByRole("button", { name: "English" }));
    expect(within(engineGroup(f)).getByRole("radio", { name: /Paradee/ })).toBeChecked();
    fireEvent.click(within(f).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(patched()).toBeTruthy());
    expect(patched()).toEqual({ engine: "paradee", voice: "af_heart" });
  });

  it("S3: an English LFM3 row → Arabic switches to Supertonic 3 and sends language, engine and ar_female", async () => {
    mockApi(routes([PARADEE, LFM3, SUPERTONIC], { listeners: [speak({ voice: "en_male" })] }));
    const f = await editForm();
    fireEvent.click(within(f).getByRole("button", { name: "Arabic" }));
    fireEvent.click(within(f).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(patched()).toBeTruthy());
    expect(patched()).toEqual({ language: "ar", engine: "supertonic", voice: "ar_female" });
  });

  it("a stored voice the language can't speak is shown as the default and replaced on the next save", async () => {
    // a legacy/hand-edited row: English LFM3 with an Arabic voice
    mockApi(routes([PARADEE, LFM3], { listeners: [speak({ voice: "ar_female" })] }));
    const f = await editForm();
    expect(within(voiceGroup(f)).getAllByRole("radio")).toHaveLength(2);
    expect(within(voiceGroup(f)).getByRole("radio", { name: /Female/ })).toBeChecked();
    expect(within(voiceGroup(f)).queryByText("ar_female")).toBeNull();
    const nameIn = within(f).getByDisplayValue("Speak EN (LFM3)");
    fireEvent.change(nameIn, { target: { value: "Speak EN 2" } });
    fireEvent.click(within(f).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(patched()).toBeTruthy());
    expect(patched()).toEqual({ name: "Speak EN 2", voice: "en_female" });
  });

  it("voices failed to load: switching the engine still PATCHes it (voice null = the server's default), no crash", async () => {
    mockApi(routes(null, { listeners: [speak()] }));
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: /Edit Speak EN \(LFM3\)/ }));
    const f = screen.getByRole("form", { name: "Edit listener" });
    await waitFor(() => expect(calls.some((c) => c.url.startsWith("/api/tts/models"))).toBe(true));
    fireEvent.click(within(engineGroup(f)).getByRole("radio", { name: /Paradee/ }));
    fireEvent.click(within(f).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(patched()).toBeTruthy());
    expect(patched()).toEqual({ engine: "paradee", voice: null });
  });

  it("a server 422 bad_voice keeps the form open and shows the reason", async () => {
    mockApi({
      ...routes([PARADEE, LFM3], { listeners: [speak()] }),
      "PATCH /api/wyoming/listeners/t2": () => json({ error: "paradee voices: af_heart", detail: "paradee voices: af_heart", code: "bad_voice", field: "voice" }, 422),
    });
    const f = await editForm();
    fireEvent.click(within(engineGroup(f)).getByRole("radio", { name: /Paradee/ }));
    fireEvent.click(within(f).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(patched()).toBeTruthy());
    expect(await within(f).findByText("Pick one of the voices shown.")).toBeInTheDocument();
    expect(screen.getByRole("form", { name: "Edit listener" })).toBeInTheDocument();
  });
});
