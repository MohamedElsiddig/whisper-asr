/**
 * #65 (approved 2026-10-30): text-to-speech engine choice in the Home Assistant listener form (DR-1 console
 * follow-up). 65a engine cards · 65b voices filtered by engine + language · 65c not downloaded / downloading ·
 * 65d presets · 65e rows. Supertonic S3 (#65f, owner 31 Oct): Arabic is Supertonic 3 on this machine's processor
 * (Female only, the Mac too). Supertonic S5 (owner Q1 = B): LFM3-Audio is retired from the console, so English is the
 * approved #60a single-engine form (Paradee, one read-only engine line, no engine cards) and a stale API's `lfm3`
 * preset or Voices row is never shown. Every request is a fake.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { VoiceModelRow, WyListener, WyOverview } from "../api/types";
import { HomeAssistantCard } from "../components/HomeAssistant";
import { VoiceModelsGroup } from "../components/VoiceModels";
import { diskSize, engineLabel, engineSub, languageDefault, languagesTag, ttsDefaultEngine, ttsEngineFor, voicesFor } from "../lib/wyoming";

const PRESETS: WyOverview["presets"] = [
  { key: "assist_en", type: "stt", name: "Assist EN", port: 10310, language: "en", engine: "whisper", model: "turbo", voice: null, available: true, reason: null },
  { key: "assist_ar", type: "stt", name: "Assist AR", port: 10312, language: "ar", engine: "whisper", model: "large-v3", voice: null, available: true, reason: null },
  { key: "speak_en", type: "tts", name: "Speak EN", port: 10314, language: "en", engine: "paradee", model: "paradee-8m-v1.2", voice: "af_heart", available: true, reason: null },
  { key: "speak_ar", type: "tts", name: "Speak AR", port: 10316, language: "ar", engine: "supertonic", model: "supertonic-3", voice: "ar_female", available: true, reason: null },
];

/** An API from before S5 that still lists the LFM3-Audio preset (never shown). */
const LFM3_PRESET: WyOverview["presets"][number] = { key: "speak_en_lfm3", type: "tts", name: "Speak EN (LFM3)", port: 10315, language: "en", engine: "lfm3", model: "lfm3-audio-2b-q8", voice: "en_female", available: true, reason: null };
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

const speak = (o: Partial<WyListener> = {}): WyListener => ({
  id: "t2", type: "tts", name: "Speak EN", enabled: true, port: 10314, language: "en", engine: "paradee", model: "paradee-8m-v1.2",
  worker_id: null, fallback_model: null, voice: "af_heart", allow: ["192.168.1.60"], allow_any: false, keep_in_history: false,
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
/** A stale pre-S5 API row: LFM3-Audio (English, GPU). The console never lists it. */
const LFM3: VoiceModelRow = {
  ...PARADEE, id: "lfm3-audio-2b-q8", engine: "lfm3", label: "LFM3-Audio 2B", languages: ["en"], runs_on: "gpu", host: "gpu-laptop",
  size_bytes: 2417083104, vram_mb: 3300, licence: "LFM Open License v1.0", revision: null,
  voices: [
    { name: "en_female", label: "English — female", languages: ["en"], default: false },
    { name: "en_male", label: "English — male", languages: ["en"], default: false },
  ],
};
const SUPERTONIC: VoiceModelRow = {
  ...PARADEE, id: "supertonic-3", engine: "supertonic", label: "Supertonic 3", languages: ["ar"], runs_on: "cpu", host: "app", size_bytes: 401215488, vram_mb: 0,
  licence: "OpenRAIL-M", repo: "Supertone/supertonic-3", revision: "724fb5ab00000000000000000000000000000000",
  voices: [{ name: "ar_female", label: "Arabic — female", languages: ["ar"], default: true }],
};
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
const linux = (models: VoiceModelRow[] = [PARADEE, SUPERTONIC], o: Partial<WyOverview> = {}) => ({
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
const engineLine = (form: HTMLElement) => form.querySelector(".tts-eng")!.textContent!;
const voiceGroup = (form: HTMLElement) => within(form).getByRole("radiogroup", { name: /Default voice/ });
const posted = () => calls.find((c) => c.method === "POST" && c.url === "/api/wyoming/listeners")?.body;

beforeEach(() => {
  act(() => setStateForTests({ workers: WORKERS as never }));
  window.location.hash = "#/system?tab=connections";
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("lib (65a/65b, S5)", () => {
  it("English defaults to Paradee, Arabic to Supertonic 3 (S3)", () => {
    expect(ttsDefaultEngine("en")).toBe("paradee");
    expect(ttsDefaultEngine("ar")).toBe("supertonic");
    expect(engineLabel({ type: "tts", engine: "supertonic", model: "supertonic-3" })).toBe("Supertonic 3");
    expect(engineLabel({ type: "tts", engine: "paradee", model: "paradee-8m-v1.2" })).toBe("Paradee");
  });
  it("S5: a retired or wrong-language engine falls back to the language default", () => {
    expect(ttsEngineFor("lfm3", "en")).toBe("paradee"); // LFM3-Audio is retired
    expect(ttsEngineFor("lfm3", "ar")).toBe("supertonic");
    expect(ttsEngineFor("supertonic", "en")).toBe("paradee");
    expect(ttsEngineFor("paradee", "en")).toBe("paradee");
    expect(ttsEngineFor(null, "ar")).toBe("supertonic");
  });
  it("S3: disk sizes in whole MB from 100 MB", () => {
    expect(diskSize(401215488)).toBe("401 MB");
    expect(diskSize(8463946)).toBe("8.46 MB");
    expect(diskSize(2417083104)).toBe("2.4 GB");
    expect(diskSize(null)).toBe("–");
  });
  it("filters voices by language and picks the language default the API's way", () => {
    expect(voicesFor(SUPERTONIC, "ar").map((v) => v.name)).toEqual(["ar_female"]);
    expect(voicesFor(SUPERTONIC, "en")).toEqual([]);
    expect(voicesFor(PARADEE, "en")).toHaveLength(4);
    expect(languageDefault({ ...PARADEE, voices: PARADEE.voices.map((v) => ({ ...v, default: false })) }, "en")).toBe("af_heart"); // none flagged: the first
    expect(languageDefault(SUPERTONIC, "ar")).toBe("ar_female");
    expect(languageDefault(PARADEE, "en")).toBe("af_heart");
    expect(languageDefault(null, "en")).toBeNull();
  });
  it("labels a voice model's languages from its list", () => {
    expect(languagesTag(["en"])).toBe("English only");
    expect(languagesTag(["ar"])).toBe("Arabic only");
    expect(languagesTag(["ar", "en"])).toBe("Arabic and English");
  });
  it("S5: every text-to-speech row says CPU (no GPU engine is left)", () => {
    const wn = () => "x";
    expect(engineSub(speak(), wn)).toBe("voice: Heart · CPU");
    expect(engineSub(speak({ engine: "supertonic", language: "ar", voice: "ar_female" }), wn)).toBe("voice: Female · CPU");
  });
});

describe("#60a / S5: one read-only engine line per language", () => {
  it("English is Paradee only: no engine cards, the CPU line with its size, the four voices; posts engine paradee", async () => {
    mockApi(linux());
    const form = await openPreset("Speak · English · Paradee (Heart) :10314");
    expect(within(form).queryByRole("radiogroup", { name: "Engine" })).toBeNull();
    expect(within(form).queryByText(/LFM3/)).toBeNull();
    expect(within(form).queryByText(/GPU/)).toBeNull();
    expect(within(form).getByText("Engine")).toBeInTheDocument();
    expect(engineLine(form)).toMatch(/^Paradee · this machine's CPU · 8\.46 MB/);
    expect(form.querySelector(".tts-eng .wsdot")!.textContent).toBe("installed");
    expect(within(form).getByRole("button", { name: "Open Workers & models" })).toBeInTheDocument();
    expect(within(voiceGroup(form)).getAllByRole("radio")).toHaveLength(4);
    expect(within(voiceGroup(form)).getByRole("radio", { name: /Heart/ })).toBeChecked();
    expect(within(form).getByText(/made on this machine, nothing is sent out/)).toBeInTheDocument();
    fireEvent.click(within(voiceGroup(form)).getByRole("radio", { name: /Fable/ }));
    fireEvent.change(within(form).getByLabelText("Add an address"), { target: { value: "192.168.1.60" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    await waitFor(() => expect(posted()).toBeTruthy());
    expect(posted()).toEqual({ type: "tts", name: "Speak EN", port: 10314, language: "en", engine: "paradee", allow: ["192.168.1.60"], allow_any: false, voice: "bm_fable" });
  });

  it("S3: the Arabic form keeps one engine, Supertonic 3 on this machine's processor, and one voice, Female", async () => {
    mockApi(linux());
    const form = await openPreset("Speak · Arabic · Supertonic 3 (Female) :10316");
    expect(within(form).queryByRole("radiogroup", { name: "Engine" })).toBeNull();
    const line = engineLine(form);
    expect(line).toMatch(/^Supertonic 3 · this machine's processor · 401 MB/);
    expect(line).not.toMatch(/LFM3|GPU/);
    const vs = voiceGroup(form);
    expect(within(vs).getAllByRole("radio").map((r) => r.closest("label")!.querySelector("b")!.textContent)).toEqual(["Femaledefault"]);
    expect(within(vs).getByText("ar_female")).toBeInTheDocument();
    expect(within(form).getByText(/the only voice for now/)).toBeInTheDocument();
    expect(within(form).getByText(/made on this machine, nothing is sent out/)).toBeInTheDocument();
    fireEvent.change(within(form).getByLabelText("Add an address"), { target: { value: "192.168.1.60" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    await waitFor(() => expect(posted()).toBeTruthy());
    expect(posted()).toMatchObject({ language: "ar", engine: "supertonic", voice: "ar_female" });
  });

  it("en → ar → en goes back to Paradee (owner Q2) and resets the voice each time", async () => {
    mockApi(linux());
    const form = await openPreset("Speak · English · Paradee (Heart) :10314");
    fireEvent.click(within(voiceGroup(form)).getByRole("radio", { name: /Puck/ }));
    fireEvent.click(within(form).getByRole("button", { name: "Arabic" }));
    expect(engineLine(form)).toMatch(/^Supertonic 3/);
    expect(within(voiceGroup(form)).getByRole("radio", { name: /Female/ })).toBeChecked();
    fireEvent.click(within(form).getByRole("button", { name: "English" }));
    expect(engineLine(form)).toMatch(/^Paradee/);
    expect(within(voiceGroup(form)).getAllByRole("radio")).toHaveLength(4);
    expect(within(voiceGroup(form)).getByRole("radio", { name: /Heart/ })).toBeChecked();
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    await waitFor(() => expect(posted()).toBeTruthy());
    expect(posted()).toMatchObject({ language: "en", engine: "paradee", voice: "af_heart" });
  });

  it("S5: a leftover English LFM3-Audio row opens on Paradee and Save PATCHes engine paradee + af_heart", async () => {
    mockApi(linux(undefined, { listeners: [speak({ name: "Speak EN (LFM3)", port: 10315, engine: "lfm3", model: "lfm3-audio-2b-q8", voice: "en_female" })] }));
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: /Edit Speak EN \(LFM3\)/ }));
    const form = screen.getByRole("form", { name: "Edit listener" });
    await within(form).findByRole("radiogroup", { name: /Default voice/ });
    expect(engineLine(form)).toMatch(/^Paradee · this machine's CPU/);
    expect(within(voiceGroup(form)).getByRole("radio", { name: /Heart/ })).toBeChecked();
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ engine: "paradee", voice: "af_heart" });
  });

  it("S3: editing an old LFM3-Audio Arabic row opens on Supertonic 3 and PATCHes the engine with ar_female", async () => {
    mockApi(linux(undefined, { listeners: [speak({ name: "Speak AR", language: "ar", engine: "lfm3", voice: "ar_male" })] }));
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: /Edit Speak AR/ }));
    const form = screen.getByRole("form", { name: "Edit listener" });
    await within(form).findByRole("radiogroup", { name: /Default voice/ });
    expect(engineLine(form)).toMatch(/^Supertonic 3 · this machine's processor/);
    expect(within(voiceGroup(form)).getByRole("radio", { name: /Female/ })).toBeChecked();
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ engine: "supertonic", voice: "ar_female" });
  });

  it("editing: a language change sends the engine and the voice with it; an untouched save sends nothing", async () => {
    mockApi(linux(undefined, { listeners: [speak({ voice: null })] }));
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: /Edit Speak EN/ }));
    let form = screen.getByRole("form", { name: "Edit listener" });
    await within(form).findByRole("radiogroup", { name: /Default voice/ });
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("form", { name: "Edit listener" })).toBeNull());
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);
    fireEvent.click(await screen.findByRole("button", { name: /Edit Speak EN/ }));
    form = screen.getByRole("form", { name: "Edit listener" });
    await within(form).findByRole("radiogroup", { name: /Default voice/ });
    fireEvent.click(within(form).getByRole("button", { name: "Arabic" }));
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ language: "ar", engine: "supertonic", voice: "ar_female" });
  });

  it("S3, this Mac: Arabic is not greyed — Supertonic 3 runs here too; English is Paradee on the Mac as well", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ platform: "darwin" })),
      "GET /api/tts/models": () => json({ models: [PARADEE, SUPERTONIC], sample: SAMPLE }),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Speak · Arabic · Supertonic 3 (Female) :10316" }));
    const form = screen.getByRole("form", { name: "New listener" });
    await within(form).findByRole("radiogroup", { name: /Default voice/ });
    const arBtn = within(form).getByRole("button", { name: "Arabic" });
    expect(arBtn).toBeEnabled();
    expect(arBtn).toHaveAttribute("aria-pressed", "true");
    expect(within(form).queryByText(/not available here/)).toBeNull();
    expect(within(form).getByText("Home Assistant lists this listener only for Arabic pipelines.")).toBeInTheDocument();
    expect(engineLine(form)).toMatch(/^Supertonic 3 · this machine's processor · 401 MB/);
    fireEvent.click(within(form).getByRole("button", { name: "English" }));
    expect(engineLine(form)).toMatch(/^Paradee · this machine's CPU/);
    expect(within(form).queryByText(/Linux GPU worker/)).toBeNull();
    fireEvent.click(within(form).getByRole("button", { name: "Arabic" }));
    expect(within(voiceGroup(form)).getAllByRole("radio")).toHaveLength(1);
  });

  it("S5: a stale API still listing LFM3-Audio changes nothing in the English form", async () => {
    mockApi(linux([PARADEE, LFM3, SUPERTONIC], { presets: [...PRESETS, LFM3_PRESET] }));
    const form = await openPreset("Speak · English · Paradee (Heart) :10314");
    expect(within(form).queryByRole("radiogroup", { name: "Engine" })).toBeNull();
    expect(within(form).queryByText(/LFM3/)).toBeNull();
    expect(within(voiceGroup(form)).getAllByRole("radio")).toHaveLength(4);
  });
});

describe("65c: Supertonic 3 not downloaded / downloading", () => {
  it("downloading: the status dot and the same Download in Voices button", async () => {
    const stDl = { ...SUPERTONIC, state: "downloading" as const, download: { status: "running", bytes: 100000000, total: 401215488, error: null, started_at: null, finished_at: null } };
    mockApi(linux([PARADEE, stDl]));
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Speak · Arabic · Supertonic 3 (Female) :10316" }));
    const form = screen.getByRole("form", { name: "New listener" });
    await within(form).findByRole("radiogroup", { name: /Default voice/ });
    expect(within(form).getByRole("button", { name: "Download in Voices" })).toBeInTheDocument();
    expect(form.querySelector(".tts-eng .wsdot")!.textContent).toBe("downloading · 25 %");
    expect(within(form).getByText("Downloading on this machine. You can save now; it speaks once the download finishes.")).toBeInTheDocument();
  });

  it("W2: a voice companion older than Supertonic says how to update it (one line, no download hint)", async () => {
    const old = { available: true, model_present: false, companion_up: true, supported: false, loaded: false };
    mockApi(linux([PARADEE, { ...SUPERTONIC, state: "absent" }], { engines: { tts: { ...overview().engines!.tts!, supertonic: old } } }));
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Speak · Arabic · Supertonic 3 (Female) :10316" }));
    const form = screen.getByRole("form", { name: "New listener" });
    await within(form).findByRole("radiogroup", { name: /Default voice/ });
    expect(within(form).getByText("Update the voice companion (make tts-up) to use Supertonic 3")).toBeInTheDocument();
    expect(within(form).queryByText(/Nothing downloads by itself/)).toBeNull();
    fireEvent.click(within(form).getByRole("button", { name: "English" }));
    expect(within(form).queryByText(/make tts-up/)).toBeNull();
  });

  it("S3: a stopped listener in a row's used-by tags keeps its tag with a muted (off)", async () => {
    const used = { ...SUPERTONIC, used_by: [{ id: "t3", name: "Speak AR", enabled: false }, { id: "t4", name: "Speak AR 2", enabled: true }] };
    mockApi({ "GET /api/tts/models": () => json({ models: [PARADEE, used], sample: SAMPLE }) });
    render(<VoiceModelsGroup />);
    const row = (await screen.findByText("supertonic-3")).closest("li")!;
    const tags = [...row.querySelectorAll(".mst .tag")];
    expect(tags.map((t) => t.textContent)).toEqual(["used by Speak AR (off)", "used by Speak AR 2"]);
    expect(tags[0].querySelector(".tts-off")).not.toBeNull();
    expect(tags[1].querySelector(".tts-off")).toBeNull();
  });

  it("QA S1: the Voices download progress uses the row's 1000-based MB (401 MB, not MiB)", async () => {
    const dl = { ...SUPERTONIC, state: "downloading" as const, download: { status: "running", bytes: 382000000, total: 401215488, error: null, started_at: null, finished_at: null } };
    const pdl = { ...PARADEE, state: "downloading" as const, download: { status: "running", bytes: 4231973, total: 8463946, error: null, started_at: null, finished_at: null } };
    mockApi({ "GET /api/tts/models": () => json({ models: [pdl, dl], sample: SAMPLE }) });
    render(<VoiceModelsGroup />);
    const row = (await screen.findByText("supertonic-3")).closest("li")!;
    expect(row.querySelector(".mdt")!.textContent).toBe("382 / 401 MB");
    expect(row.querySelector(".msz")!.textContent).toBe("401 MB");
    const prow = screen.getByText("paradee-8m-v1.2").closest("li")!;
    expect(prow.querySelector(".mdt")!.textContent).toBe("4.23 / 8.46 MB");
    expect(prow.querySelector(".msz")!.textContent).toBe("8.46 MB");
  });

  it("S3 (#65c): Supertonic 3 not downloaded names Supertonic 3; Download in Voices only opens Voices", async () => {
    mockApi(linux([PARADEE, { ...SUPERTONIC, state: "absent", engine_state: { ready: false, reason: "model_missing" } }]));
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Speak · Arabic · Supertonic 3 (Female) :10316" }));
    const form = screen.getByRole("form", { name: "New listener" });
    await within(form).findByRole("radiogroup", { name: /Default voice/ });
    expect(form.querySelector(".tts-eng .wsdot")!.textContent).toBe("not downloaded");
    expect(within(form).getByText("Nothing downloads by itself. You can save now; it speaks once Supertonic 3 is downloaded.")).toBeInTheDocument();
    expect(within(form).getByRole("button", { name: "Play a sample of Female" })).toBeDisabled();
    fireEvent.click(within(form).getByRole("button", { name: "Download in Voices" }));
    expect(window.location.hash).toBe("#/system?tab=workers");
    expect(calls.some((c) => c.method !== "GET")).toBe(false);
  });

  it("English Paradee present: the button stays Open Workers & models, no download hint", async () => {
    mockApi(linux([PARADEE, { ...SUPERTONIC, state: "absent" }]));
    const form = await openPreset("Speak · English · Paradee (Heart) :10314");
    expect(within(form).getByRole("button", { name: "Open Workers & models" })).toBeInTheDocument();
    expect(within(form).queryByText(/Nothing downloads by itself/)).toBeNull();
    expect(within(form).queryByText("Not downloaded yet")).toBeNull();
  });
});

describe("65d/65e: presets strip and rows (S5)", () => {
  it("the presets are Speak EN (Paradee) then Speak AR; a stale LFM3-Audio preset is never offered", async () => {
    mockApi(linux(undefined, { presets: [...PRESETS.slice(0, 3), LFM3_PRESET, PRESETS[3]] }));
    render(<HomeAssistantCard />);
    await screen.findByText("No listeners yet");
    const pres = screen.getAllByRole("button", { name: /:\d{5}$/ }).map((b) => b.textContent);
    expect(pres.slice(2)).toEqual(["Speak · English · Paradee (Heart) :10314", "Speak · Arabic · Supertonic 3 (Female) :10316"]);
    expect(screen.queryByRole("button", { name: /LFM3/ })).toBeNull();
  });

  it("text-to-speech rows say CPU: Paradee and Supertonic 3", async () => {
    const ar = speak({ id: "t3", name: "Speak AR", port: 10316, language: "ar", engine: "supertonic", model: "supertonic-3", voice: "ar_female" });
    mockApi(linux(undefined, { listeners: [speak(), ar] }));
    render(<HomeAssistantCard />);
    await screen.findByText("Speak AR");
    const cells = [...document.querySelectorAll("table.ha-lt td[data-l='Engine']")].map((s) => [s.firstChild!.textContent, s.querySelector("small")!.textContent]);
    expect(cells).toEqual([["Paradee", "voice: Heart · CPU"], ["Supertonic 3", "voice: Female · CPU"]]);
  });

  it("Voices: Paradee English only, Supertonic 3 Arabic only; a stale LFM3-Audio row is not listed", async () => {
    mockApi({ "GET /api/tts/models": () => json({ models: [PARADEE, LFM3, SUPERTONIC], sample: SAMPLE }) });
    render(<VoiceModelsGroup />);
    expect(await screen.findByText("Arabic only")).toBeInTheDocument();
    expect(screen.getAllByText("English only")).toHaveLength(1);
    expect(screen.queryByText("lfm3-audio-2b-q8")).toBeNull();
    expect(screen.queryByText(/LFM3|Linux GPU worker|GPU memory while speaking/)).toBeNull();
    expect(document.querySelectorAll(".tts-g li.mrow")).toHaveLength(2);
  });

  it("S3 Voices: the Supertonic 3 row runs on this machine's processor, 401 MB, one Arabic voice", async () => {
    mockApi({ "GET /api/tts/models": () => json({ models: [PARADEE, { ...SUPERTONIC, state: "absent" }], sample: SAMPLE }) });
    render(<VoiceModelsGroup />);
    const row = (await screen.findByText("supertonic-3")).closest("li")!;
    expect(row.querySelector(".mspd")!.textContent).toMatch(/^this machine's processor · about 1 s for a short sentence · no GPU memory/);
    expect(row.querySelector(".msz")!.textContent).toBe("401 MB");
    expect(within(row).getByRole("button", { name: "Download · 401 MB" })).toBeInTheDocument();
    expect(row.querySelector(".tts-vl")!.textContent).toBe("Voices: Female (default) · Arabic");
    expect(screen.getByText("Paradee (English) and Supertonic 3 (Arabic) run inside the app on this machine's processor")).toBeInTheDocument();
  });
});
