/**
 * P11 S5 (#64i–m, approved 2026-10-30; owner 1 Nov: an English Parakeet listener runs Parakeet directly, no language
 * check, the fallback answers only when Parakeet is too slow or unavailable). Every request is a fake.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { WorkerInfo, WyListener, WyOverview, WyRecentStt } from "../api/types";
import { HomeAssistantCard } from "../components/HomeAssistant";
import { engineLabel, engineSub, fallbackTag, listenerStatus, modelShort, parakeetCardWhy, stripText, sttOutcome } from "../lib/wyoming";

const PRESETS: WyOverview["presets"] = [
  { key: "assist_en", type: "stt", name: "Assist EN", port: 10310, language: "en", engine: "parakeet", model: "parakeet-v2", fallback_model: "turbo", voice: null, available: true },
  { key: "assist_ar", type: "stt", name: "Assist AR", port: 10312, language: "ar", engine: "whisper", model: "large-v3", voice: null, available: true },
];
const overview = (o: Partial<WyOverview> = {}): WyOverview => ({
  bind: "127.0.0.1", ports: { from: 10310, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [],
  limits: { max_listeners: 8 }, reserved_ports: [1234, 9000, 9001, 10320, 10400], presets: PRESETS, listeners: [], ...o,
});
const listener = (o: Partial<WyListener> = {}): WyListener => ({
  id: "l1", type: "stt", name: "Assist EN", enabled: true, port: 10310, language: "en", engine: "whisper", model: "turbo",
  worker_id: null, fallback_model: null, voice: null, allow: ["192.168.1.60"], allow_any: false, keep_in_history: false,
  vocabulary: true, state: "listening", reason: null, recent: [], engine_state: null, denied: 0, last_denied: null, ...o,
});
const pk = (o: Partial<WyListener> = {}) =>
  listener({ engine: "parakeet", model: "parakeet-v2", fallback_model: "turbo", engine_state: { ready: true, reason: null, fallback_ready: true }, ...o });
const rec = (o: Partial<WyRecentStt> = {}): WyRecentStt => ({
  at: new Date().toISOString(), peer: "192.168.1.60", audio_sec: 2.1, language: "en", engine: "parakeet", model: "parakeet-v2",
  worker: "gpu-laptop", fallback_from: null, latency_ms: 210, outcome: "ok", chars: 25, heard: "turn on the kitchen light", gpu: null,
  model_requested: "parakeet-v2", fallback_reason: null, language_probability: null, ...o,
});
const WORKERS = [{ id: "w1", name: "gpu-laptop", is_default: true, enabled: true, available: true }] as unknown as WorkerInfo[];
const name = (id: string | null) => (id === "w2" ? "other-box" : "gpu-laptop");

const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
let calls: { method: string; url: string; body: any }[] = [];
function mockApi(routes: Record<string, (body: any) => Response>) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ method, url, body });
      const h = routes[`${method} ${url.split("?")[0]}`];
      return h ? h(body) : json({ error: "not found", detail: "not found" }, 404);
    }),
  );
}
const voices = () => json({ models: [], sample: { en: "", ar: "" } });

beforeEach(() => {
  act(() => setStateForTests({ workers: WORKERS }));
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("lib/wyoming · Parakeet listeners", () => {
  it("names the engine and the fallback (no language check: slow or unavailable only)", () => {
    expect(engineLabel(pk())).toBe("Parakeet v2");
    expect(engineLabel({ type: "stt", engine: "whisper", model: "parakeet-v2" })).toBe("Parakeet v2");
    expect(modelShort("parakeet-v2")).toBe("Parakeet v2");
    expect(modelShort("large-v3")).toBe("Large-v3");
    expect(modelShort("turbo")).toBe("Turbo");
    expect(engineSub(pk(), name)).toBe("gpu-laptop · → Turbo if Parakeet is slow or unavailable");
    expect(engineSub(pk({ fallback_model: "large-v3" }), name)).toBe("gpu-laptop · → Large-v3 if Parakeet is slow or unavailable");
    expect(engineSub(pk({ engine_state: { ready: true, reason: null, fallback_ready: false } }), name)).toBe("gpu-laptop · no fallback: Turbo isn't installed");
    expect(engineSub(listener(), name)).toBe("gpu-laptop");
  });

  it("64m: amber Listening · on fallback while the fallback answers, red Engine missing without one", () => {
    expect(listenerStatus(pk())).toEqual({ tone: "ok", icon: "dot", text: "Listening" });
    const amber = listenerStatus(pk({ engine_state: { ready: false, reason: "model_missing", fallback_ready: true } }));
    expect(amber).toEqual({ tone: "warn", icon: "warn", text: "Listening · on fallback", strip: { tone: "amber", kind: "fallback" } });
    const red = listenerStatus(pk({ engine_state: { ready: false, reason: "model_missing", fallback_ready: false } }));
    expect(red).toEqual({ tone: "bad", icon: "stop", text: "Engine missing", strip: { tone: "red", kind: "engine" } });
    expect(listenerStatus(pk({ engine_state: { ready: false, reason: "offline", fallback_ready: false } })).text).toBe("Listening · worker offline");
    // a Whisper listener is unaffected
    expect(listenerStatus(listener()).text).toBe("Listening");
  });

  it("stripText words every reason, with and without the fallback", () => {
    const o = { workerName: "gpu-laptop", bind: "127.0.0.1" };
    const es = (reason: any, fallback_ready = true) => pk({ engine_state: { ready: false, reason, fallback_ready } });
    expect(stripText(es("model_missing"), "fallback", o)).toEqual({ b: "Parakeet v2 isn't downloaded on gpu-laptop.", rest: " Whisper Turbo answers meanwhile." });
    expect(stripText(es("addon_missing"), "fallback", o).b).toBe("Parakeet v2 isn't available on gpu-laptop — update the worker.");
    expect(stripText(es("not_supported"), "fallback", o).b).toBe("gpu-laptop can't run Parakeet v2.");
    expect(stripText(pk({ fallback_model: "large-v3", engine_state: { ready: false, reason: "model_missing", fallback_ready: true } }), "fallback", o).rest).toBe(" Whisper Large-v3 answers meanwhile.");
    expect(stripText(es("model_missing", false), "engine", o)).toEqual({
      b: "Parakeet v2 isn't downloaded on gpu-laptop.",
      rest: " Whisper Turbo, its fallback, isn't installed either, so Home Assistant gets an error until you download one of them.",
    });
    expect(stripText(es("offline", false), "offline", o)).toEqual({ b: "gpu-laptop isn't answering.", rest: " Home Assistant gets an error until it is back." });
    expect(parakeetCardWhy("model_missing", "gpu-laptop")).toBe("not downloaded on gpu-laptop · Workers & models");
    expect(parakeetCardWhy("addon_missing", "gpu-laptop")).toBe("not on gpu-laptop · update the worker");
    expect(parakeetCardWhy(null, "gpu-laptop")).toBeNull();
  });

  it("64l: the fallback tag comes from fallback_reason", () => {
    expect(fallbackTag(rec())).toBeUndefined();
    expect(fallbackTag(rec({ fallback_reason: "timeout" }))).toBe("fallback · Parakeet too slow");
    expect(fallbackTag(rec({ fallback_reason: "unavailable" }))).toBe("fallback · Parakeet unavailable");
    expect(fallbackTag(rec({ fallback_reason: "not_english" }))).toBe("fallback · not English");
    expect(fallbackTag(rec({ fallback_from: "w1" }))).toBe("fallback");
    expect(sttOutcome(rec({ model: "turbo", fallback_reason: "timeout" }))).toEqual({ ok: true, text: "Answered", tag: "fallback · Parakeet too slow" });
  });
});

describe("64i/64j/64k · the form", () => {
  it("the English preset is Parakeet v2 with Turbo as its fallback, and saves engine parakeet (review W1: no 422 bad_model)", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": voices,
      "POST /api/wyoming/listeners": (b) => json(pk({ ...b, id: "new" }), 201),
    });
    render(<HomeAssistantCard />);
    const pre = await screen.findByRole("button", { name: "English · Parakeet v2 :10310" });
    expect(screen.getByText(/English falls back to Whisper Turbo\./)).toBeInTheDocument();
    fireEvent.click(pre);
    const form = screen.getByRole("form", { name: "New listener" });
    const eng = within(form).getByRole("radiogroup", { name: "Engine" });
    const pkRadio = within(eng).getByRole("radio", { name: /Parakeet v2/ });
    expect(pkRadio).toBeEnabled();
    expect(pkRadio).toBeChecked();
    expect(within(eng).getByText("fastest for English · no word list")).toBeInTheDocument();
    const fb = within(form).getByLabelText("If Parakeet v2 can't answer") as HTMLSelectElement;
    expect(fb.value).toBe("turbo");
    expect([...fb.options].map((o) => o.textContent)).toEqual(["Use Whisper Turbo (recommended)", "Use Whisper Large-v3"]);
    expect(within(form).getByText(/Answers when Parakeet v2 is too slow or unavailable\./)).toBeInTheDocument();
    expect(within(form).getByText("Parakeet v2 and its fallback run here.")).toBeInTheDocument();
    expect(within(form).getByText("Parakeet v2 can't take a word list — only the Whisper fallback uses it.")).toBeInTheDocument();
    fireEvent.change(fb, { target: { value: "large-v3" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add listener" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({
      type: "stt", name: "Assist EN", port: 10310, language: "en", engine: "parakeet", allow: [], allow_any: false,
      model: "parakeet-v2", fallback_model: "large-v3", worker_id: null, vocabulary: true, keep_in_history: false,
    });
  });

  it("How this works opens a region with the owner's wording: no language check, Turbo when slow or unavailable", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview()), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "English · Parakeet v2 :10310" }));
    const btn = screen.getByRole("button", { name: "How this works" });
    expect(btn).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("region", { name: "How Parakeet v2 and the fallback work" })).toBeNull();
    fireEvent.click(btn);
    expect(btn).toHaveAttribute("aria-expanded", "true");
    const how = screen.getByRole("region", { name: "How Parakeet v2 and the fallback work" });
    expect(btn).toHaveAttribute("aria-controls", how.id);
    expect(how.textContent).toMatch(/There is no language check/);
    expect(how.textContent).toMatch(/too slow.*or unavailable, Whisper Turbo answers instead/);
    expect(how.textContent).not.toMatch(/80 %|not clearly English/);
    expect(how.textContent).toMatch(/Parakeet v2 \(English\)/);
  });

  it("a new listener starts on Turbo; picking Parakeet shows the fallback; Arabic moves to Large-v3 and hides it", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview()), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add listener" }));
    const form = screen.getByRole("form", { name: "New listener" });
    const eng = within(form).getByRole("radiogroup", { name: "Engine" });
    expect(within(eng).getByRole("radio", { name: /Whisper Turbo/ })).toBeChecked();
    expect(within(form).queryByLabelText("If Parakeet v2 can't answer")).toBeNull();
    fireEvent.click(within(eng).getByRole("radio", { name: /Parakeet v2/ }));
    expect(within(form).getByLabelText("If Parakeet v2 can't answer")).toBeInTheDocument();
    fireEvent.click(within(form).getByRole("button", { name: "Arabic" }));
    expect(within(eng).getByRole("radio", { name: /Parakeet v2/ })).toBeDisabled();
    expect(within(eng).getByRole("radio", { name: /Whisper Large-v3/ })).toBeChecked();
    expect(within(form).queryByLabelText("If Parakeet v2 can't answer")).toBeNull();
    expect(within(form).getByText("Your names and words are sent as hints to Whisper.")).toBeInTheDocument();
  });

  it("Edit: Whisper → Parakeet sends engine, model and fallback; Parakeet → Turbo sends fallback null", async () => {
    let row = listener();
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [row] })),
      "GET /api/tts/models": voices,
      "PATCH /api/wyoming/listeners/l1": (b) => json((row = { ...row, ...b })),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist EN" }));
    let form = screen.getByRole("form", { name: "Edit listener" });
    fireEvent.click(within(form).getByRole("radio", { name: /Parakeet v2/ }));
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ engine: "parakeet", model: "parakeet-v2", fallback_model: "turbo" });
    await waitFor(() => expect(screen.queryByRole("form")).toBeNull());

    calls = [];
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist EN" }));
    form = screen.getByRole("form", { name: "Edit listener" });
    expect(within(form).getByRole("radio", { name: /Parakeet v2/ })).toBeChecked();
    fireEvent.click(within(form).getByRole("radio", { name: /Whisper Turbo/ }));
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ engine: "whisper", model: "turbo", fallback_model: null });
  });

  it("review S3: a new listener from the English preset gets Parakeet + its fallback back after en → ar → en", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview()), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "English · Parakeet v2 :10310" }));
    const form = screen.getByRole("form", { name: "New listener" });
    const eng = within(form).getByRole("radiogroup", { name: "Engine" });
    fireEvent.click(within(form).getByRole("button", { name: "Arabic" }));
    expect(within(eng).getByRole("radio", { name: /Whisper Large-v3/ })).toBeChecked();
    fireEvent.click(within(form).getByRole("button", { name: "English" }));
    expect(within(eng).getByRole("radio", { name: /Parakeet v2/ })).toBeChecked();
    expect((within(form).getByLabelText("If Parakeet v2 can't answer") as HTMLSelectElement).value).toBe("turbo");
  });

  it("review W3: Parakeet is off for any language but English (an Auto listener can't save it)", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [listener({ language: "auto" })] })), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist EN" }));
    const form = screen.getByRole("form", { name: "Edit listener" });
    expect(within(form).getByRole("radio", { name: /Parakeet v2/ })).toBeDisabled();
    expect(within(form).getByText("English only: set the language to English")).toBeInTheDocument();
  });

  it("Edit: an unchanged Parakeet listener only sends what changed (the fallback)", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [pk()] })),
      "GET /api/tts/models": voices,
      "PATCH /api/wyoming/listeners/l1": (b) => json(pk(b)),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist EN" }));
    const form = screen.getByRole("form", { name: "Edit listener" });
    fireEvent.change(within(form).getByLabelText("If Parakeet v2 can't answer"), { target: { value: "large-v3" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ fallback_model: "large-v3" });
  });

  it("64m: editing a listener whose Parakeet isn't downloaded keeps the card selectable with the reason in amber", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [pk({ engine_state: { ready: false, reason: "model_missing", fallback_ready: true } })] })),
      "GET /api/tts/models": voices,
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist EN" }));
    const form = screen.getByRole("form", { name: "Edit listener" });
    const radio = within(form).getByRole("radio", { name: /Parakeet v2/ });
    expect(radio).toBeEnabled();
    expect(radio).toBeChecked();
    const why = within(form).getByText("not downloaded on gpu-laptop · Workers & models");
    expect(why).toHaveClass("ha-d", "amb");
  });
});

describe("64l/64m · the listener row and Last requests", () => {
  it("shows the engine, its fallback, the answering model and a fallback tag", async () => {
    const l = pk({ recent: [rec({ model: "turbo", latency_ms: 6900, fallback_reason: "timeout" }), rec(), rec({ model: "turbo", fallback_reason: "unavailable", latency_ms: 520 })] });
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [l] })), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    const row = (await screen.findByText("Home Assistant shows “Assist EN”")).closest("tr")!;
    expect(within(row).getByText("Parakeet v2")).toBeInTheDocument();
    expect(within(row).getByText("gpu-laptop · → Turbo if Parakeet is slow or unavailable")).toBeInTheDocument();
    expect(within(row).getByText("Listening")).toBeInTheDocument();
    // the last request: latency, the model that answered, and the tag
    const last = row.querySelector('[data-l="Last request"] small')!;
    expect(last.textContent).toBe("6.9 s · Turbofallback");
    expect(within(last as HTMLElement).getByText("fallback")).toHaveClass("ha-fb");

    fireEvent.click(within(row).getByRole("button", { name: "Details for Assist EN" }));
    expect(screen.getByText(/the Turbo fallback isn't listed/)).toBeInTheDocument();
    const rq = screen.getAllByRole("columnheader", { name: "Engine" }).at(-1)!.closest("table")!;
    const rows = within(rq).getAllByRole("row").slice(1);
    expect(rows.map((r) => within(r).getAllByRole("cell")[3].textContent)).toEqual(["Turbo", "Parakeet v2", "Turbo"]);
    expect(within(rows[0]).getByText("fallback · Parakeet too slow")).toBeInTheDocument();
    expect(within(rows[1]).queryByText(/fallback/)).toBeNull();
    expect(within(rows[2]).getByText("fallback · Parakeet unavailable")).toBeInTheDocument();
  });

  it("amber on fallback: strip with Open Workers & models; red without a fallback", async () => {
    const amber = pk({ engine_state: { ready: false, reason: "model_missing", fallback_ready: true } });
    const red = pk({ id: "l2", name: "Kitchen", port: 10311, engine_state: { ready: false, reason: "addon_missing", fallback_ready: false } });
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [amber, red] })), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    expect(await screen.findByText("Listening · on fallback")).toBeInTheDocument();
    expect(screen.getByText("Parakeet v2 isn't downloaded on gpu-laptop.")).toBeInTheDocument();
    expect(screen.getByText(/Whisper Turbo answers meanwhile\./)).toBeInTheDocument();
    expect(screen.getByText("Engine missing")).toBeInTheDocument();
    expect(screen.getByText("Parakeet v2 isn't available on gpu-laptop — update the worker.")).toBeInTheDocument();
    expect(screen.getByText("gpu-laptop · no fallback: Turbo isn't installed")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Open Workers & models" })).toHaveLength(2);
    // the header counts the red one
    expect(screen.getByText("1 not listening")).toBeInTheDocument();
  });

  it("P11 S1b: addon_missing on the native Mac worker says to run make setup-parakeet (not 'update the worker')", async () => {
    // unit: the strip and the engine card's sub-line
    const es = pk({ engine_state: { ready: false, reason: "addon_missing", fallback_ready: true } });
    expect(stripText(es, "fallback", { workerName: "This Mac", bind: "127.0.0.1", workerNative: true })).toEqual({
      b: "Parakeet v2 isn't set up on This Mac — run make setup-parakeet.",
      rest: " Whisper Turbo answers meanwhile.",
    });
    expect(parakeetCardWhy("addon_missing", "This Mac", true)).toBe("not set up on This Mac · run make setup-parakeet");
    // a CUDA worker keeps its wording
    expect(stripText(es, "fallback", { workerName: "gpu-laptop", bind: "127.0.0.1", workerNative: false }).b).toBe("Parakeet v2 isn't available on gpu-laptop — update the worker.");
    // the card: the default worker is the builtin native "This Mac"
    act(() => setStateForTests({ workers: [{ id: "wm", name: "This Mac", kind: "native", builtin: true, is_default: true, enabled: true, available: true }] as unknown as WorkerInfo[] }));
    const red = pk({ engine_state: { ready: false, reason: "addon_missing", fallback_ready: false } });
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [red] })), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    expect(await screen.findByText("Parakeet v2 isn't set up on This Mac — run make setup-parakeet.")).toBeInTheDocument();
    expect(screen.queryByText(/update the worker/)).toBeNull();
  });

  it("not_supported offers Pick another worker (opens Edit)", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [pk({ engine_state: { ready: false, reason: "not_supported", fallback_ready: true } })] })),
      "GET /api/tts/models": voices,
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Pick another worker" }));
    expect(screen.getByRole("form", { name: "Edit listener" })).toBeInTheDocument();
  });
});
