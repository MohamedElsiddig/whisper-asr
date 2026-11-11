/**
 * P6-5 — the cloud transcription screens (#67a1–67e, all approved by the owner on 6 Nov). Every cloud worker, key hint,
 * price, cost and job state here is [sample]: no real key, no provider is ever called (the API client is spied on or
 * `fetch` is stubbed).
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { getState, setStateForTests } from "../api/store";
import type { CloudCatalogue, Health, JobDetail, Provider, Settings, WorkerInfo } from "../api/types";
import { CloudWorkerForm } from "../components/CloudWorkerForm";
import { GpuSharing } from "../components/GpuSharing";
import { IdleBlock } from "../components/IdleBlock";
import { JobCard, resetRunLocalForTests } from "../components/JobCard";
import { HomeAssistantCard } from "../components/HomeAssistant";
import { ApiError } from "../api/client";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { ModelsSection } from "../components/Models";
import { NewTranscription } from "../components/NewTranscription";
import { defaultWorker, WorkerSelect, WorkersCard } from "../components/Workers";
import { WorkerSetup } from "../components/WorkerSetup";
import { cloudErrorKind, cloudFailure, cloudState, cloudTestText, fmtCost, fmtUsdHour, localDefault, resetCatalogueForTests, runLocalLabel } from "../lib/cloud";
import { LiveSession, liveWorkerId } from "../lib/liveSession";
import { downloadWorker, modelWorker } from "../lib/models";
import { RecorderProvider } from "../lib/RecorderContext";

// ---------------------------------------------------------------- [sample] fixtures
const CATALOGUE: CloudCatalogue = {
  providers: [
    { id: "groq", label: "Groq", base_url: "https://api.groq.com/openai/v1", region: "US", max_upload_mb: 25, format: "flac", privacy_note: "", models: [
      { id: "whisper-large-v3-turbo", segments: true, translate: false, prompt: true, max_sec: null, usd_per_hour: 0.04, min_billed_sec: 10 },
      { id: "whisper-large-v3", segments: true, translate: true, prompt: true, max_sec: null, usd_per_hour: 0.111, min_billed_sec: 10 },
    ] },
    { id: "openai", label: "OpenAI", base_url: "https://api.openai.com/v1", region: "US", max_upload_mb: 25, format: "mp3", privacy_note: "", models: [
      { id: "whisper-1", segments: true, translate: true, prompt: true, max_sec: null, usd_per_hour: 0.36, min_billed_sec: 0, deprecated: true },
      { id: "gpt-4o-transcribe", segments: false, translate: false, prompt: true, max_sec: 1400, usd_per_hour: 0.36, min_billed_sec: 0 },
      { id: "gpt-4o-mini-transcribe", segments: false, translate: false, prompt: true, max_sec: 1400, usd_per_hour: 0.18, min_billed_sec: 0 },
    ] },
  ],
};
const mac = (o: Partial<WorkerInfo> = {}): WorkerInfo => ({
  id: "wk_mac", name: "This Mac", kind: "native", url: "http://host.docker.internal:9001", has_token: true, token_hint: "••••08e3", model: null,
  is_default: true, enabled: true, builtin: true, status: "ready", device: "Apple M5 Max", model_line: "Apple M5 Max · large-v3-turbo", latency_ms: 10,
  last_seen_at: null, models_capable: true, available: true, ...o,
});
const NOW = Date.now() / 1000;
const groq = (o: Partial<WorkerInfo> = {}, c: Partial<NonNullable<WorkerInfo["cloud"]>> = {}): WorkerInfo => ({
  id: "wk_groq", name: "Groq", kind: "cloud", provider: "groq", url: "https://api.groq.com/openai/v1", has_token: true, token_hint: "••••7Qa1",
  model: "whisper-large-v3-turbo", is_default: false, enabled: true, builtin: false, status: "ready", device: "Groq", model_line: "Groq · whisper-large-v3-turbo · cloud",
  latency_ms: null, last_seen_at: null, models_capable: false, available: true,
  cloud: { privacy_note: "Audio leaves this machine. It is sent to Groq (US) for transcription and billed to your key.", usd_per_hour: 0.04, timestamps: "segment", last_test_at: NOW - 120, rate_limited_until: null, ...c },
  ...o,
});
const openai = (o: Partial<WorkerInfo> = {}, c: Partial<NonNullable<WorkerInfo["cloud"]>> = {}): WorkerInfo =>
  groq({ id: "wk_oai", name: "OpenAI", provider: "openai", url: "https://api.openai.com/v1", token_hint: "••••3f9a", model: "gpt-4o-mini-transcribe", ...o }, { usd_per_hour: 0.18, timestamps: "approx", last_test_at: null, ...c });
const settings = (o: Partial<Settings> = {}): Settings =>
  ({ audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto", final_model: "turbo", live_model: "turbo", job_default_worker: null, ...o }) as Settings;
const health = (): Health =>
  ({ status: "healthy", error: null, limits: { max_upload_mb: 2048 }, decoding: "greedy",
    worker: { online: true, backend: "mlx", model_present: true, model_loaded: false, model_path: "/m", model_id: "mlx-community/whisper-large-v3-turbo", lmstudio: false, models_dir: "/models" } }) as unknown as Health;
const savedOpenAi: Provider = { id: "pv_oai", kind: "openai", label: "OpenAI", base_url: null, model: "gpt-5", has_key: true, key_hint: "••••3f9a", is_default: true, enabled: true, last_test: null };

function state(o: { workers?: WorkerInfo[]; settings?: Partial<Settings>; providers?: Provider[] } = {}) {
  act(() =>
    setStateForTests({
      host: null, hostStatus: "absent", hostError: null,
      workers: o.workers ?? [mac(), groq()], routing: { fallback: "next_ready" },
      settings: settings(o.settings), health: health(), providers: o.providers ?? [], jobs: [],
    }),
  );
}

beforeEach(() => {
  resetCatalogueForTests();
  resetRunLocalForTests();
  vi.spyOn(api, "cloudCatalogue").mockResolvedValue(CATALOGUE);
  vi.spyOn(api, "providers").mockResolvedValue([]);
  vi.spyOn(api, "workers").mockResolvedValue({ workers: [mac(), groq()], routing: { fallback: "next_ready" } });
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
  act(() => setStateForTests({ host: null, hostStatus: "absent", workers: null, settings: null, providers: null, jobs: [] }));
});

// ---------------------------------------------------------------- lib
describe("#67 lib/cloud", () => {
  it("prices per hour of audio and the cost chip never says $0.00", () => {
    expect(fmtUsdHour(0.04)).toBe("~$0.04");
    expect(fmtUsdHour(0.111)).toBe("~$0.11");
    expect(fmtUsdHour(null)).toBeNull();
    expect(fmtCost(0)).toBe("< $0.01");
    expect(fmtCost(0.004)).toBe("< $0.01");
    expect(fmtCost(0.0512)).toBe("$0.05");
    expect(fmtCost(null)).toBeNull();
  });
  it("status words: ready / untested / rate limited / key rejected / no key", () => {
    expect(cloudState(groq())).toBe("ready");
    expect(cloudState(groq({}, { last_test_at: null }))).toBe("untested");
    expect(cloudState(groq({ status: "rate_limited" }))).toBe("rate_limited");
    expect(cloudState(groq({ status: "auth_failed" }))).toBe("auth_failed");
    expect(cloudState(groq({ status: "no_key", has_token: false }))).toBe("no_key");
  });
  it("the server's failure text → one sentence per code (67d3)", () => {
    expect(cloudErrorKind("Groq rejected the API key: update it in System > Workers")).toBe("auth");
    expect(cloudErrorKind("OpenAI account has no credit or quota left: check billing")).toBe("quota");
    expect(cloudErrorKind("Groq has been unreachable for over 10 min")).toBe("unavailable");
    expect(cloudFailure({ error: "Groq rejected the API key: update it in System → Workers", cloud_provider: "groq" })).toEqual({ sentence: "Groq rejected the API key — update it in System → Workers.", workersLink: true });
    expect(cloudFailure({ error: "OpenAI account has no credit or quota left: check billing", cloud_provider: "openai" }).sentence).toBe("Your OpenAI account has no credit left.");
    expect(cloudFailure({ error: "Groq has been unreachable for over 10 min", cloud_provider: "groq" })).toEqual({ sentence: "Groq has been unreachable for over 10 minutes.", workersLink: false });
  });
  it("review W8: the job's error_code decides; the text is only a fallback for old jobs", () => {
    // a code wins over misleading text
    expect(cloudErrorKind("Groq has been unreachable for over 10 min", "cloud_auth")).toBe("auth");
    expect(cloudErrorKind("rejected the API key", "cloud_quota")).toBe("quota");
    expect(cloudErrorKind("", "cloud_no_key")).toBe("no_key");
    expect(cloudErrorKind("", "cloud_unavailable")).toBe("unavailable");
    expect(cloudErrorKind("", "cloud_refused")).toBe("refused");
    // an unknown code is never guessed from the text
    expect(cloudErrorKind("Groq rejected the API key", "cloud_something_new")).toBe("other");
    // no code: the old text still maps; anything else is "other"
    expect(cloudErrorKind("Groq rejected the API key: update it", null)).toBe("auth");
    expect(cloudErrorKind("chunk 3 failed: decode error", undefined)).toBe("other");
    expect(cloudFailure({ error: "audio too long for this model", cloud_provider: "openai", error_code: "cloud_refused" })).toEqual({ sentence: "OpenAI refused this recording: audio too long for this model.", workersLink: false });
    expect(cloudFailure({ error: "x", cloud_provider: "groq", error_code: "cloud_no_key" }).workersLink).toBe(true);
  });
  it("review W8: a key that worked in a job is not 'untested'", () => {
    expect(cloudState(groq({}, { last_test_at: null, last_ok_at: NOW - 30 }))).toBe("ready");
    expect(cloudState(groq({}, { last_test_at: null, last_ok_at: null }))).toBe("untested");
  });
  it("Test results (67a4)", () => {
    // the status code is named only when the answer carried one
    expect(cloudTestText({ ok: false, error: "Groq answered 403: invalid api key" }, "groq").text).toBe("✗ Groq rejected this key (403). Check it on console.groq.com → API keys.");
    expect(cloudTestText({ ok: false, error: "Invalid API Key" }, "openai").text).toBe("✗ OpenAI rejected this key. Check it on platform.openai.com → API keys.");
    expect(cloudTestText({ ok: true, models: ["a", "b"] }, "groq").text).toBe("✓ Key works · 2 models · free check, no audio sent");
    expect(cloudTestText({ ok: false, error: "Groq answered 401: Invalid API Key" }, "groq").text).toBe("✗ Groq rejected this key (401). Check it on console.groq.com → API keys.");
    expect(cloudTestText({ ok: false, error: "connect error" }, "groq").text).toBe("✗ Can't reach Groq — check the internet connection.");
  });
  it("Run on This Mac goes to the local default, never a cloud row", () => {
    expect(localDefault([groq(), mac()])?.id).toBe("wk_mac");
    expect(runLocalLabel(mac())).toBe("Run on This Mac");
    expect(runLocalLabel(mac({ builtin: false, kind: "openai_compatible", name: "gpu-laptop" }))).toBe("Run on gpu-laptop");
  });
});

// ---------------------------------------------------------------- never Default / GPU sharing / Live / Models
describe("#67 a cloud worker is never the default, never in GPU sharing, never Live", () => {
  it("defaultWorker and the Models owner skip cloud rows", () => {
    const list = [groq(), mac({ is_default: false })];
    expect(defaultWorker(list)?.id).toBe("wk_mac");
    expect(defaultWorker([groq()])).toBeNull();
    expect(modelWorker([groq()])).toBeNull();
    expect(downloadWorker([groq()])).toBeNull();
  });
  it("Live: a cloud worker id becomes null (F21); a local one is kept", () => {
    expect(liveWorkerId("wk_groq", [mac(), groq()])).toBeNull();
    expect(liveWorkerId("wk_mac", [mac(), groq()])).toBe("wk_mac");
    expect(liveWorkerId(null, [mac()])).toBeNull();
  });
  it("Live: the session is created with worker_id: null when the job was sent to Groq", async () => {
    state();
    const f = vi.fn(async () => new Response(JSON.stringify({ session_id: "ls1" }), { status: 200, headers: { "Content-Type": "application/json" } }));
    const s = new LiveSession({ channels: 1, language: "auto", prompt: "", workerId: "wk_groq" }, () => 0, f as unknown as typeof fetch);
    await s.start();
    const body = JSON.parse(String((f.mock.calls[0] as unknown as [string, RequestInit])[1].body));
    expect(body).toHaveProperty("worker_id", null);
    s.end?.();
  });
  it("Live: with the worker list not loaded, a 422 cloud_not_allowed is retried once with worker_id: null", async () => {
    act(() => setStateForTests({ workers: null }));
    const f = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ reason: "cloud_not_allowed" }), { status: 422, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ session_id: "ls2" }), { status: 200, headers: { "Content-Type": "application/json" } }));
    const s = new LiveSession({ channels: 1, language: "auto", prompt: "", workerId: "wk_unknown_cloud" }, () => 0, f as unknown as typeof fetch);
    await s.start();
    const bodies = f.mock.calls.map((c) => JSON.parse(String((c as unknown as [string, RequestInit])[1].body)));
    expect(bodies.map((b) => b.worker_id)).toEqual(["wk_unknown_cloud", null]);
    expect(s.state.sessionId).toBe("ls2");
  });
  it("Live: any other 422 is not retried", async () => {
    act(() => setStateForTests({ workers: null }));
    const f = vi.fn().mockResolvedValue(new Response(JSON.stringify({ reason: "bad_model" }), { status: 422, headers: { "Content-Type": "application/json" } }));
    const s = new LiveSession({ channels: 1, language: "auto", prompt: "", workerId: "wk_x" }, () => 0, f as unknown as typeof fetch);
    await s.start();
    expect(f).toHaveBeenCalledTimes(1);
  });
  it("Home Assistant: a cloud worker is never offered in Runs on, and a cloud pin shows as the default", async () => {
    state();
    const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
    const pinned = { id: "l1", type: "stt", name: "Assist EN", enabled: true, port: 10310, language: "en", engine: "whisper", model: "turbo", worker_id: "wk_groq", fallback_model: null, voice: null,
      allow: ["192.168.1.60"], allow_any: false, keep_in_history: false, vocabulary: true, state: "listening", reason: null, recent: [], engine_state: null, denied: 0, last_denied: null };
    const ov = { bind: "127.0.0.1", ports: { from: 10310, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [], limits: { max_listeners: 8 }, reserved_ports: [9000],
      presets: [{ key: "assist_en", type: "stt", name: "Assist EN", port: 10311, language: "en", engine: "whisper", model: "turbo", voice: null, available: true }], listeners: [pinned], engines: {} };
    vi.stubGlobal("fetch", vi.fn(async (u: RequestInfo | URL) => (String(u).startsWith("/api/wyoming") ? json(ov) : String(u).startsWith("/api/tts/models") ? json({ models: [], sample: {} }) : json({ error: "nf" }, 404))));
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist EN" }));
    const sel = within(screen.getByRole("form", { name: "Edit listener" })).getAllByRole("combobox").find((x) => [...(x as HTMLSelectElement).options].some((o) => /^Default worker/.test(o.text))) as HTMLSelectElement;
    expect(sel.value).toBe(""); // the hand-made cloud pin reads as the default worker
    const names = [...sel.options].map((o) => o.textContent);
    expect(names.some((n) => /This Mac/.test(n ?? ""))).toBe(true);
    expect(names.some((n) => /Groq/.test(n ?? ""))).toBe(false);
    expect([...sel.options].map((o) => o.value)).not.toContain("wk_groq");
  });
  it("Workers: the cloud row has no Default radio and no Dashboard", () => {
    state();
    render(<WorkersCard />);
    const radios = screen.getAllByRole("radio", { name: "Default" });
    expect(radios).toHaveLength(1);
    const row = screen.getByText("api.groq.com · whisper-large-v3-turbo").closest("li")!;
    expect(within(row).queryByRole("radio")).toBeNull();
    expect(within(row).queryByRole("button", { name: /dashboard/i })).toBeNull();
    expect(within(row).getByText("A cloud service can't be the system default")).toBeInTheDocument();
  });
  it("GPU sharing never offers a cloud worker (backend options or the worker list)", async () => {
    state();
    const json = (b: unknown) => new Response(JSON.stringify(b), { status: 200, headers: { "Content-Type": "application/json" } });
    const share = { policy: "smart", may_unload: [], rule: "idle", protected: [], worker: "auto", margin_mb: 600, min_resident_sec: 10, source: "lmstudio", applies: true,
      domain: { worker_id: "wk_mac", worker_name: "This Mac", lm_base_url: "http://h:1234/v1", lm_host: "h:1234", shared: true, why: "same machine" },
      memory: { kind: "unified", total_mb: 49152, free_mb: 31744 }, footprints: [], events: [],
      worker_options: [{ id: "wk_mac", name: "This Mac", default: true, same_machine: true }, { id: "wk_groq", name: "Groq", default: false, same_machine: false }] };
    vi.stubGlobal("fetch", vi.fn(async (u: RequestInfo | URL) => (String(u) === "/api/gpu-share" ? json(share) : String(u) === "/api/gpu-share/lmstudio" ? json([]) : json({}))));
    render(<GpuSharing />);
    fireEvent.click(await screen.findByRole("button", { name: "Change" }));
    const sel = await screen.findByLabelText("Share memory with");
    const names = [...(sel as HTMLSelectElement).options].map((o) => o.textContent ?? "");
    expect(names.some((n) => n.includes("This Mac"))).toBe(true);
    expect(names.some((n) => n.includes("Groq"))).toBe(false);
  });
  it("IdleBlock draws nothing for a cloud worker", () => {
    state();
    const get = vi.spyOn(api.workers.idle, "get");
    const { container } = render(<IdleBlock workerId="wk_groq" />);
    expect(container).toBeEmptyDOMElement();
    expect(get).not.toHaveBeenCalled();
  });
  it("67e: Models leaves cloud out and points at Workers", () => {
    state();
    vi.spyOn(api, "voiceModels").mockResolvedValue({ models: [] } as never);
    render(<RecorderProvider confirmFn={() => true}><ModelsSection /></RecorderProvider>);
    expect(screen.getByText(/Cloud services aren't listed here: nothing is downloaded/)).toBeInTheDocument();
    // #71-5: the footnote is one line; the notes open with "How this works ▾"
    expect(screen.getByText(/cloud models are set on their worker row\.$/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /How this works/ }));
    expect(screen.getByRole("link", { name: "Workers" })).toHaveAttribute("href", "#/system?tab=machine&sec=workers");
    const block = document.querySelector(".models") as HTMLElement;
    expect(within(block).queryByText(/Groq/)).toBeNull();
    expect(block.querySelector(".ktag.cloud")).toBeNull();
  });
});

// ---------------------------------------------------------------- 67a
describe("#67a the Add worker chooser and the cloud form", () => {
  it("67a1: a third card, Use a cloud service, opens the cloud form", async () => {
    state({ workers: [mac()] });
    render(<WorkerSetup onClose={() => {}} />);
    const card = screen.getByRole("radio", { name: /Use a cloud service/ });
    expect(screen.getByText("Groq or OpenAI transcribes with your API key. Audio leaves this machine.")).toBeInTheDocument();
    fireEvent.click(card);
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("form", { name: "Add a cloud service" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Add a cloud service" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByText("How do you want to add a worker?")).toBeInTheDocument();
  });

  it("67a2: no URL field; model cards with chips; privacy note; Test sends the draft; Add Groq saves it", async () => {
    state({ workers: [mac()] });
    const test = vi.spyOn(api, "testWorkerDraft").mockResolvedValue({ ok: true, latency_ms: 80, models: ["whisper-large-v3-turbo", "whisper-large-v3"] });
    const add = vi.spyOn(api, "addWorker").mockResolvedValue(groq({}, { last_test_at: null }));
    const done = vi.fn();
    render(<CloudWorkerForm onDone={done} />);
    expect(screen.queryByLabelText(/URL/)).toBeNull();
    const group = await screen.findByRole("radiogroup", { name: /Model/ });
    const radios = within(group).getAllByRole("radio");
    expect(radios).toHaveLength(2);
    await waitFor(() => expect(radios[0]).toBeChecked());
    expect(within(group).getAllByText("line timestamps")).toHaveLength(2);
    expect(within(group).getByText("~$0.04 per hour")).toBeInTheDocument();
    expect(within(group).getByText("~$0.11 per hour")).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("Audio leaves this machine. It is sent to Groq (US) for transcription and billed to your key.");
    expect(screen.getByLabelText("Name")).toHaveValue("Groq");
    expect(screen.getByText("Not tested yet — Test is free and sends no audio")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/API key/), { target: { value: "gsk_sampleKEYnotreal" } });
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect(await screen.findByText("✓ Key works · 2 models · free check, no audio sent")).toBeInTheDocument();
    expect(test).toHaveBeenCalledWith(expect.objectContaining({ kind: "cloud", provider: "groq", model: "whisper-large-v3-turbo", token: "gsk_sampleKEYnotreal" }));
    fireEvent.click(radios[1]);
    fireEvent.click(screen.getByRole("button", { name: "Add Groq" }));
    await waitFor(() => expect(add).toHaveBeenCalledWith(expect.objectContaining({ kind: "cloud", provider: "groq", model: "whisper-large-v3", name: "Groq", token: "gsk_sampleKEYnotreal" })));
    expect(add.mock.calls[0][0]).not.toHaveProperty("is_default");
    await waitFor(() => expect(done).toHaveBeenCalled());
  });

  it("67a3: OpenAI with the saved Documents key — copied on the server, never shown; approx and deprecated chips", async () => {
    state({ workers: [mac()], providers: [savedOpenAi] });
    const add = vi.spyOn(api, "addWorker").mockResolvedValue(openai());
    render(<CloudWorkerForm onDone={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "OpenAI" }));
    expect(screen.getByLabelText("Name")).toHaveValue("OpenAI");
    const group = await screen.findByRole("radiogroup", { name: /Model/ });
    await waitFor(() => expect(within(group).getAllByRole("radio")).toHaveLength(3));
    // cheapest current model first and pre-selected; the deprecated whisper-1 last
    const r = within(group).getAllByRole("radio");
    expect(r.map((x) => (x as HTMLInputElement).value)).toEqual(["gpt-4o-mini-transcribe", "gpt-4o-transcribe", "whisper-1"]);
    await waitFor(() => expect(r[0]).toBeChecked());
    expect(within(group).getAllByText("timestamps approximate (±30 s)")).toHaveLength(2);
    expect(within(group).getByText("deprecated · ends 26 Feb 2027")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: /Use my saved OpenAI key/ }));
    expect(screen.getByText("Uses the Documents OpenAI key ••••3f9a — copied when you save")).toBeInTheDocument();
    fireEvent.click(within(group).getByRole("radio", { name: /gpt-4o-mini-transcribe/ }));
    fireEvent.click(screen.getByRole("button", { name: "Add OpenAI" }));
    await waitFor(() => expect(add).toHaveBeenCalledWith(expect.objectContaining({ kind: "cloud", provider: "openai", model: "gpt-4o-mini-transcribe", key_from_provider: "pv_oai" })));
    expect(add.mock.calls[0][0]).not.toHaveProperty("token");
  });

  it("67a3: without a saved OpenAI key there is no checkbox", async () => {
    state({ workers: [mac()] });
    render(<CloudWorkerForm onDone={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "OpenAI" }));
    await screen.findByRole("radiogroup", { name: /Model/ });
    expect(screen.queryByRole("checkbox", { name: /Use my saved OpenAI key/ })).toBeNull();
  });

  it("67a4: a rejected key says where to fix it, and saving untested is allowed", async () => {
    state({ workers: [mac()] });
    vi.spyOn(api, "testWorkerDraft").mockResolvedValue({ ok: false, latency_ms: 90, error: "Groq answered 401: Invalid API Key" });
    const add = vi.spyOn(api, "addWorker").mockResolvedValue(groq());
    render(<CloudWorkerForm onDone={() => {}} />);
    await screen.findByRole("radiogroup", { name: /Model/ });
    fireEvent.change(screen.getByLabelText(/API key/), { target: { value: "gsk_bad0123456789abcdef" } });
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect(await screen.findByText("✗ Groq rejected this key (401). Check it on console.groq.com → API keys.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add Groq" }));
    await waitFor(() => expect(add).toHaveBeenCalled());
  });

  it("asks for a key before saving a new worker", async () => {
    state({ workers: [mac()] });
    const add = vi.spyOn(api, "addWorker");
    render(<CloudWorkerForm onDone={() => {}} />);
    const group = await screen.findByRole("radiogroup", { name: /Model/ });
    // The first catalogue model is picked by an effect after the cards render: wait for it, else "Pick a model." races.
    await waitFor(() => expect(within(group).getAllByRole("radio").some((r) => (r as HTMLInputElement).checked)).toBe(true));
    fireEvent.click(screen.getByRole("button", { name: "Add Groq" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Paste your Groq API key.");
    expect(add).not.toHaveBeenCalled();
  });
});

// ---------------------------------------------------------------- 67b
describe("#67b the Workers row", () => {
  it("67b1: badge, host · model, key hint, price, privacy line, switch, Test · Edit · Remove, fallback legend", () => {
    state();
    render(<WorkersCard />);
    const row = screen.getByText("api.groq.com · whisper-large-v3-turbo").closest("li")!;
    expect(within(row).getByText("cloud")).toHaveClass("ktag", "cloud");
    expect(within(row).getByText("••••7Qa1")).toBeInTheDocument();
    expect(within(row).getByText("~$0.04 per hour of audio")).toBeInTheDocument();
    expect(within(row).getByText("line timestamps")).toBeInTheDocument();
    expect(within(row).getByRole("note")).toHaveTextContent("Audio leaves this machine. It is sent to Groq (US)");
    expect(within(row).getByRole("switch", { name: /Default for new transcriptions/ })).toHaveAttribute("aria-checked", "false");
    expect(within(row).getAllByRole("button").map((b) => b.textContent)).toEqual(["Test", "Edit", "Remove"]);
    expect(screen.getByText("· never a cloud service")).toBeInTheDocument();
  });
  it("no cloud row: the legend and the list stay as they were", () => {
    state({ workers: [mac()] });
    render(<WorkersCard />);
    expect(screen.queryByText(/never a cloud service/)).toBeNull();
  });
  it("67b2: the switch saves job_default_worker; on, the who-uses-what line appears; off sets it to null", async () => {
    state();
    const save = vi.spyOn(api, "saveSettings").mockImplementation(async (s) => settings(s as Partial<Settings>));
    const { unmount } = render(<WorkersCard />);
    fireEvent.click(screen.getByRole("switch", { name: /Default for new transcriptions/ }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ job_default_worker: "wk_groq" }));
    expect(await screen.findByText("New transcriptions:")).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: /Default for new transcriptions/ })).toHaveAttribute("aria-checked", "true");
    // #71: the machine noun comes from the host (no host read yet here → "This machine", never a hard-coded Mac)
    expect(screen.getByText(/Live, dictation, Home Assistant, MCP and the API:/).parentElement).toHaveTextContent("This machine");
    // This Mac keeps its Default radio
    expect(screen.getByRole("radio", { name: "Default" })).toBeChecked();
    fireEvent.click(screen.getByRole("switch", { name: /Default for new transcriptions/ }));
    await waitFor(() => expect(save).toHaveBeenLastCalledWith({ job_default_worker: null }));
    unmount();
  });
  it("67b2: one cloud row at a time — turning another on moves it", async () => {
    state({ workers: [mac(), groq(), openai({}, { last_test_at: NOW - 60 })], settings: { job_default_worker: "wk_groq" } });
    const save = vi.spyOn(api, "saveSettings").mockImplementation(async (s) => settings(s as Partial<Settings>));
    render(<WorkersCard />);
    const sw = screen.getAllByRole("switch", { name: /Default for new transcriptions/ });
    expect(sw.map((s) => s.getAttribute("aria-checked"))).toEqual(["true", "false"]);
    fireEvent.click(sw[1]);
    await waitFor(() => expect(save).toHaveBeenCalledWith({ job_default_worker: "wk_oai" }));
    await waitFor(() => expect(screen.getAllByRole("switch", { name: /Default for new transcriptions/ }).map((s) => s.getAttribute("aria-checked"))).toEqual(["false", "true"]));
  });
  it("67b3: status words, and no switch without a working key", () => {
    state({ workers: [mac(), groq({ id: "a", name: "Groq A" }, { last_test_at: null }), groq({ id: "b", name: "Groq B", status: "rate_limited" }, { rate_limited_until: NOW + 600 }),
      groq({ id: "c", name: "Groq C", status: "auth_failed" }), groq({ id: "d", name: "Groq D", status: "no_key", has_token: false, token_hint: null })] });
    render(<WorkersCard />);
    const row = (n: string) => screen.getByText(n).closest("li")!;
    expect(row("Groq A")).toHaveTextContent(/untested/i);
    expect(row("Groq A")).toHaveTextContent("press Test — free, no audio");
    expect(row("Groq B")).toHaveTextContent(/rate limited/i);
    expect(row("Groq B")).toHaveTextContent(/until \d\d:\d\d · jobs wait/);
    expect(row("Groq C")).toHaveTextContent(/key rejected/i);
    expect(within(row("Groq C")).getByRole("alert")).toHaveTextContent("Groq rejected the API key. Edit to paste a new one.");
    expect(row("Groq D")).toHaveTextContent(/no key/i);
    expect(row("Groq D")).toHaveTextContent("add a key · Edit");
    for (const n of ["Groq C", "Groq D"]) {
      const sw = within(row(n)).getByRole("switch");
      expect(sw).toBeDisabled();
      expect(row(n)).toHaveTextContent("needs a working key first");
    }
    expect(within(row("Groq A")).getByRole("switch")).not.toBeDisabled();
  });
  it("a deprecated row says when it ends", () => {
    state({ workers: [mac(), openai({ model: "whisper-1" }, { deprecated: true, usd_per_hour: 0.36, timestamps: "segment" })] });
    render(<WorkersCard />);
    expect(screen.getByText("deprecated · ends 26 Feb 2027")).toBeInTheDocument();
  });
  it("the typed key is never rendered as text, never kept after saving, never stored", async () => {
    state({ workers: [mac()] });
    const KEY = "gsk_sampleSECRETnotreal123";
    vi.spyOn(api, "addWorker").mockResolvedValue(groq());
    render(<CloudWorkerForm onDone={() => {}} />);
    await screen.findByRole("radiogroup", { name: /Model/ });
    const input = screen.getByLabelText(/API key/) as HTMLInputElement;
    expect(input).toHaveAttribute("type", "password");
    expect(input).toHaveAttribute("autocomplete", "new-password");
    fireEvent.change(input, { target: { value: KEY } });
    expect(document.body.textContent).not.toContain(KEY);
    fireEvent.click(screen.getByRole("button", { name: "Add Groq" }));
    await waitFor(() => expect(input.value).toBe(""));
    expect(document.body.innerHTML).not.toContain(KEY);
    expect(JSON.stringify({ ...localStorage })).not.toContain(KEY);
    expect(JSON.stringify(getState().workers)).not.toContain(KEY);
  });
  it("review W4: editing without a new key tests the saved key, even with another model picked", async () => {
    state();
    const saved = vi.spyOn(api, "testWorker").mockResolvedValue({ ok: true, latency_ms: 50, models: ["whisper-large-v3"] });
    const draft = vi.spyOn(api, "testWorkerDraft");
    render(<CloudWorkerForm initial={groq()} onDone={() => {}} />);
    const group = await screen.findByRole("radiogroup", { name: /Model/ });
    fireEvent.click(within(group).getAllByRole("radio").find((r) => (r as HTMLInputElement).value === "whisper-large-v3")!);
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    await waitFor(() => expect(saved).toHaveBeenCalledWith("wk_groq"));
    expect(draft).not.toHaveBeenCalled();
  });
  it("review W5: editing keeps a model that is not in the catalogue as its own card", async () => {
    state();
    const upd = vi.spyOn(api, "updateWorker").mockResolvedValue(groq());
    render(<CloudWorkerForm initial={groq({ model: "distil-whisper-sample" }, { usd_per_hour: null })} onDone={() => {}} />);
    const group = await screen.findByRole("radiogroup", { name: /Model/ });
    const custom = within(group).getByRole("radio", { name: /distil-whisper-sample/ });
    expect(custom).toBeChecked();
    expect(within(group).getByText("custom · set before")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Groq x" } });
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(() => expect(upd).toHaveBeenCalledWith("wk_groq", { name: "Groq x" })); // #69a: only the fields you changed
  });
  it("Edit opens the cloud form, with the service fixed and the key kept unless typed", async () => {
    state();
    const upd = vi.spyOn(api, "updateWorker").mockResolvedValue(groq({ name: "Groq turbo" }));
    render(<WorkersCard />);
    const row = screen.getByText("api.groq.com · whisper-large-v3-turbo").closest("li")!;
    fireEvent.click(within(row).getByRole("button", { name: "Edit" }));
    const form = await within(row).findByRole("form", { name: "Edit Groq" });
    expect(within(form).getByRole("button", { name: "OpenAI" })).toBeDisabled();
    expect(within(form).getByText("saved ••••7Qa1 · leave empty to keep")).toBeInTheDocument();
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Groq turbo" } });
    fireEvent.click(within(form).getByRole("button", { name: /Save/ }));
    await waitFor(() => expect(upd).toHaveBeenCalledWith("wk_groq", { name: "Groq turbo" })); // #69a: only the fields you changed
  });
  it("Test on the row uses the saved key and shows the result in words", async () => {
    state();
    const t = vi.spyOn(api, "testWorker").mockResolvedValue({ ok: true, latency_ms: 60, models: ["whisper-large-v3-turbo", "whisper-large-v3"] });
    render(<WorkersCard />);
    const row = screen.getByText("api.groq.com · whisper-large-v3-turbo").closest("li")!;
    fireEvent.click(within(row).getByRole("button", { name: "Test" }));
    expect(await within(row).findByText("✓ Key works · 2 models · free check, no audio sent")).toBeInTheDocument();
    expect(t).toHaveBeenCalledWith("wk_groq");
  });
});

// ---------------------------------------------------------------- 67c
describe("#67c New transcription", () => {
  const open = () => {
    render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
    fireEvent.click(screen.getByRole("button", { name: /^Options/ }));
  };
  it("67c1: Local / Cloud optgroups; keyless and rejected rows are disabled with the reason", () => {
    state({ workers: [mac(), groq(), openai({ status: "no_key", has_token: false }), groq({ id: "x", name: "Groq old", status: "auth_failed" })] });
    render(<WorkerSelect value="" onChange={() => {}} />);
    const sel = screen.getByRole("combobox", { name: "Worker" });
    expect([...sel.querySelectorAll("optgroup")].map((g) => g.label)).toEqual(["Local", "Cloud — audio leaves this machine"]);
    expect(within(sel).getByRole("option", { name: "Groq · whisper-large-v3-turbo" })).not.toBeDisabled();
    expect(within(sel).getByRole("option", { name: "OpenAI · gpt-4o-mini-transcribe (no key)" })).toBeDisabled();
    expect(within(sel).getByRole("option", { name: "Groq · whisper-large-v3-turbo (Groq old) (key rejected)" })).toBeDisabled();
    expect(within(sel).getByRole("option", { name: "Default · This Mac" })).toBeInTheDocument();
  });
  it("67c1: no cloud rows — a flat list as before", () => {
    state({ workers: [mac()] });
    render(<WorkerSelect value="" onChange={() => {}} />);
    expect(screen.getByRole("combobox", { name: "Worker" }).querySelectorAll("optgroup")).toHaveLength(0);
  });
  it("67c2: Groq picked — the model is read-only, the note carries the price, Live stays on This Mac, the summary says so", () => {
    state();
    open();
    expect(screen.getByRole("combobox", { name: "Model" })).toBeInTheDocument();
    fireEvent.change(screen.getByRole("combobox", { name: "Worker" }), { target: { value: "wk_groq" } });
    expect(screen.queryByRole("combobox", { name: "Model" })).toBeNull();
    const ro = screen.getByRole("status", { name: "Model" });
    expect(ro).toHaveTextContent("whisper-large-v3-turbo");
    expect(ro).toHaveAttribute("title", "Set on the Groq worker (System → Workers)");
    const note = screen.getAllByRole("note").find((n) => /Audio leaves this machine/.test(n.textContent ?? ""))!;
    expect(note).toHaveTextContent("It is sent to Groq (US) for transcription and billed to your key. ~$0.04 per hour of audio");
    expect(screen.getByText("Live stays on This Mac").parentElement).toHaveTextContent("Live stays on This Mac — only the final transcript goes to Groq.");
    expect(document.querySelector(".sum")).toHaveTextContent("Auto · Groq (cloud) · whisper-large-v3-turbo ·");
  });
  it("67c3: the cloud default for new transcriptions — first option, note with Change → Workers", () => {
    state({ settings: { job_default_worker: "wk_groq" } });
    open();
    expect(screen.getByRole("option", { name: "Default · Groq (cloud)" })).toBeInTheDocument();
    const note = screen.getAllByRole("note").find((n) => /Audio leaves this machine/.test(n.textContent ?? ""))!;
    expect(note).toHaveTextContent("Groq is the default for new transcriptions · ~$0.04 per hour of audio · Change");
    expect(within(note).getByRole("link", { name: "Change" })).toHaveAttribute("href", "#/system?tab=workers");
    expect(document.querySelector(".sum")).toHaveTextContent("Default · Groq (cloud) · whisper-large-v3-turbo");
  });
  it("review W6: a cloud default with a rejected key is not shown as working — a warning with the fix", () => {
    state({ workers: [mac(), groq({ status: "auth_failed" })], settings: { job_default_worker: "wk_groq" } });
    open();
    expect(screen.getByRole("option", { name: "Default · Groq (cloud, key rejected)" })).toBeInTheDocument();
    const warn = screen.getByRole("alert");
    expect(warn).toHaveTextContent("Groq is the default for new transcriptions, but its API key was rejected. New uploads and recordings are refused until it's fixed.");
    expect(within(warn).getByRole("link", { name: "Fix it in Workers" })).toHaveAttribute("href", "#/system?tab=workers");
    expect(screen.queryByText(/Audio leaves this machine/)).toBeNull();
  });
  it("review W6: the Workers footer says a keyless default refuses new transcriptions", () => {
    state({ workers: [mac(), groq({ status: "no_key", has_token: false })], settings: { job_default_worker: "wk_groq" } });
    render(<WorkersCard />);
    expect(screen.getByText("It has no key: new transcriptions are refused until you fix the key or turn the switch off.")).toBeInTheDocument();
  });
  it("a picked cloud worker whose key stops working is un-picked", () => {
    state();
    open();
    fireEvent.change(screen.getByRole("combobox", { name: "Worker" }), { target: { value: "wk_groq" } });
    expect(screen.getByRole("status", { name: "Model" })).toBeInTheDocument();
    act(() => setStateForTests({ workers: [mac(), groq({ status: "auth_failed" })] }));
    expect(screen.getByRole("combobox", { name: "Worker" })).toHaveValue("");
    expect(screen.getByRole("combobox", { name: "Model" })).toBeInTheDocument();
  });
  it("picking This Mac again brings the Model select back and drops the note", () => {
    state();
    open();
    const w = screen.getByRole("combobox", { name: "Worker" });
    fireEvent.change(w, { target: { value: "wk_groq" } });
    fireEvent.change(w, { target: { value: "wk_mac" } });
    expect(screen.getByRole("combobox", { name: "Model" })).toBeInTheDocument();
    expect(screen.queryByText(/Audio leaves this machine/)).toBeNull();
  });
});

// ---------------------------------------------------------------- 67d
const job = (o: Partial<JobDetail> = {}): JobDetail =>
  ({ id: "j1", filename: "[sample] call.m4a", source: "upload", size_bytes: 1, status: "done", progress: 1, eta_sec: null, queue_position: null, error: null,
    created_at: new Date().toISOString(), started_at: null, finished_at: new Date().toISOString(), processing_sec: 4, speed_x: 30, segment_count: 1,
    audio_sec: 120, language_req: "auto", language: "en", prompt: "", audio_available: true, documents: { status: "none", files: [] },
    segments: [{ idx: 0, start: 0, end: 3, text: "[sample] one" }], worker_id: "wk_groq", worker_label: "Groq", model: "whisper-large-v3-turbo",
    cloud_provider: "groq", cloud_model: "whisper-large-v3-turbo", cloud_sent_sec: 120, cloud_requests: 1, cost_usd_est: 0.0512, timestamps_approx: false, ...o }) as unknown as JobDetail;
const stubFetch = () =>
  vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } })));

describe("#67d the job", () => {
  it("67d1: on Groq · model, and the cloud + estimate chips", () => {
    state();
    stubFetch();
    render(<JobCard job={job()} onNew={() => {}} />);
    const h = document.querySelector(".jh")!;
    expect(h.querySelector(".fname small")).toHaveTextContent("on Groq · whisper-large-v3-turbo");
    expect(h.querySelector(".fname small")).not.toHaveTextContent("Turbo");
    const chip = within(h as HTMLElement).getByText("Cloud · Groq");
    expect(chip).toHaveAttribute("title", "Audio was sent to Groq (US) for transcription");
    expect(within(h as HTMLElement).getByText("≈ $0.05 · estimate")).toHaveAttribute("title", "Groq list price × audio sent; the bill comes from Groq");
    expect(within(h as HTMLElement).queryByText(/timestamps approximate/)).toBeNull();
  });
  it("67d2: the approximate-timestamps chip only when the job says so; a tiny cost reads < $0.01", () => {
    state();
    stubFetch();
    render(<JobCard job={job({ cloud_provider: "openai", cloud_model: "gpt-4o-transcribe", timestamps_approx: true, cost_usd_est: 0.001 })} onNew={() => {}} />);
    expect(screen.getByText("timestamps approximate (±30 s)")).toHaveClass("jchip", "warn");
    expect(screen.getByText("≈ < $0.01 · estimate")).toBeInTheDocument();
  });
  it("a local job has no cloud chips", () => {
    state();
    stubFetch();
    render(<JobCard job={job({ cloud_provider: null, cloud_model: null, cost_usd_est: null, worker_label: "This Mac", model: "large-v3-turbo" })} onNew={() => {}} />);
    expect(screen.queryByText(/Cloud ·/)).toBeNull();
    expect(screen.queryByText(/estimate/)).toBeNull();
  });
  it("67d3: failed on the cloud — the sentence, Retry · Run on This Mac (local id) · Open Workers", async () => {
    state();
    stubFetch();
    const retry = vi.spyOn(api, "retry").mockResolvedValue(job({ id: "j2", status: "queued", cloud_provider: null }));
    render(<JobCard job={job({ status: "failed", error: "Groq rejected the API key: update it in System → Workers", cost_usd_est: 0, segments: [], segment_count: 0 })} onNew={() => {}} />);
    const box = screen.getByRole("alert");
    expect(box).toHaveTextContent("Groq rejected the API key — update it in System → Workers.");
    expect(box).toHaveTextContent("Nothing was transcribed and nothing was billed. Run on This Mac uses your own machine instead.");
    expect(screen.getByRole("button", { name: /Retry/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Workers" })).toHaveAttribute("href", "#/system?tab=workers");
    expect(screen.queryByText(/estimate/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Run on This Mac/ }));
    await waitFor(() => expect(retry).toHaveBeenCalledWith("j1", undefined, "wk_mac"));
  });
  it("review W2: a failed Run on This Mac shows its error and changes nothing else", async () => {
    state();
    stubFetch();
    vi.spyOn(api, "retry").mockRejectedValue(new ApiError(409, "Groq has no API key [sample]"));
    const cancel = vi.spyOn(api, "cancel");
    render(<JobCard job={job({ status: "failed", error: "Groq rejected the API key", cost_usd_est: 0 })} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Run on This Mac/ }));
    expect(await screen.findByText(/Couldn't start it on This Mac: Groq has no API key/)).toBeInTheDocument();
    expect(cancel).not.toHaveBeenCalled();
  });
  it("review W3: a double click starts one job", async () => {
    state();
    stubFetch();
    let release!: (j: JobDetail) => void;
    const retry = vi.spyOn(api, "retry").mockImplementation(() => new Promise((r) => (release = r)));
    render(<JobCard job={job({ status: "failed", error: "Groq rejected the API key", cost_usd_est: 0 })} onNew={() => {}} />);
    const b = screen.getByRole("button", { name: /Run on This Mac/ });
    fireEvent.click(b);
    fireEvent.click(b);
    expect(retry).toHaveBeenCalledTimes(1);
    expect(b).toBeDisabled();
    await act(async () => release(job({ id: "j9", status: "queued", cloud_provider: null })));
  });
  it("review W2: a cancelled cloud job offers Run on This Mac", () => {
    state();
    stubFetch();
    render(<JobCard job={job({ status: "cancelled", segments: [], segment_count: 0 })} onNew={() => {}} />);
    expect(screen.getByRole("button", { name: /Run on This Mac/ })).toBeInTheDocument();
  });
  it("67d3: an outage has no Open Workers link", () => {
    state();
    stubFetch();
    render(<JobCard job={job({ status: "failed", error: "Groq has been unreachable for over 10 min", cost_usd_est: 0 })} onNew={() => {}} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Groq has been unreachable for over 10 minutes.");
    expect(screen.queryByRole("link", { name: "Open Workers" })).toBeNull();
    expect(screen.getByRole("button", { name: /Run on This Mac/ })).toBeInTheDocument();
  });
  it("a local failure keeps the old copy, with no Run on This Mac", () => {
    state();
    stubFetch();
    render(<JobCard job={job({ status: "failed", error: "worker offline", cloud_provider: null })} onNew={() => {}} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Transcription failed: worker offline");
    expect(screen.queryByRole("button", { name: /Run on This Mac/ })).toBeNull();
  });
  it("67d4: queued behind a rate limit — Waiting · Groq rate limit, resume time, parts kept, Run on This Mac · Cancel", async () => {
    state({ workers: [mac(), groq({ status: "rate_limited" }, { rate_limited_until: NOW + 900 })] });
    stubFetch();
    const cancel = vi.spyOn(api, "cancel").mockResolvedValue(job({ status: "cancelled" }));
    const retry = vi.spyOn(api, "retry").mockResolvedValue(job({ id: "j3", status: "queued", cloud_provider: null }));
    render(<JobCard job={job({ status: "queued", queue_position: 1, chunks_done: 2, chunks_total: 6, cost_usd_est: 0.02, segments: [], segment_count: 0 })} onNew={() => {}} />);
    expect(screen.getByText("Waiting · Groq rate limit")).toBeInTheDocument();
    expect(screen.getByText(/Groq's rate limit is reached — this job resumes about \d\d:\d\d\./)).toBeInTheDocument();
    expect(screen.getByText(/2 of 6 parts are done and kept\. Run on This Mac to finish it now on your own machine\./)).toBeInTheDocument();
    expect(screen.getByText("≈ $0.02 so far · estimate")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Run on This Mac/ }));
    await waitFor(() => expect(retry).toHaveBeenCalledWith("j1", undefined, "wk_mac"));
    // review W2: the replacement is started FIRST; the old job is cancelled only afterwards
    await waitFor(() => expect(cancel).toHaveBeenCalledWith("j1"));
    expect(retry.mock.invocationCallOrder[0]).toBeLessThan(cancel.mock.invocationCallOrder[0]);
  });
  it("67d4: Cancel is disabled while Run on This Mac is starting the replacement", async () => {
    state({ workers: [mac(), groq({ status: "rate_limited" }, { rate_limited_until: NOW + 900 })] });
    stubFetch();
    vi.spyOn(api, "retry").mockImplementation(() => new Promise(() => {}));
    render(<JobCard job={job({ status: "queued", queue_position: 1, segments: [], segment_count: 0 })} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Run on This Mac/ }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled());
  });
  it("67d4: the job's own cloud_wait_until decides (review W8), even with the worker not rate limited", () => {
    const at = new Date(); at.setHours(14, 5, 0, 0); if (at.getTime() < Date.now()) at.setDate(at.getDate() + 1);
    state();
    stubFetch();
    render(<JobCard job={job({ status: "queued", queue_position: 1, segments: [], segment_count: 0, cloud_wait_until: at.getTime() / 1000 })} onNew={() => {}} />);
    expect(screen.getByText("Groq's rate limit is reached — this job resumes about 14:05.")).toBeInTheDocument();
  });
  it("a queued cloud job with cloud_wait_until: null is a normal queued job", () => {
    state({ workers: [mac(), groq({ status: "rate_limited" }, { rate_limited_until: NOW + 900 })] });
    stubFetch();
    render(<JobCard job={job({ status: "queued", queue_position: 1, segments: [], segment_count: 0, cloud_wait_until: null })} onNew={() => {}} />);
    expect(screen.queryByText(/rate limit/)).toBeNull();
  });
});

describe("#67 chips: text contrast ≥ 4.5:1 on their own fill", () => {
  const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
  const lum = (hex: string) => {
    const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  };
  const ratio = (a: string, b: string) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  const token = (sel: string, name: string) => {
    const start = css.indexOf(`${sel} {`);
    const block = css.slice(start, css.indexOf("}", start));
    return block.match(new RegExp(`${name.replace(/-/g, "\\-")}:\\s*(#[0-9a-fA-F]{6})`))![1];
  };
  for (const [theme, sel] of [["light", ":root"], ["dark", "[data-theme=dark]"]] as const) {
    it(`${theme}: warn (amber), bad (red), ok (green), the privacy note text`, () => {
      expect(ratio(token(sel, "--amber"), token(sel, "--amber-soft"))).toBeGreaterThanOrEqual(4.5);
      expect(ratio(token(sel, "--red"), token(sel, "--red-soft"))).toBeGreaterThanOrEqual(4.5);
      expect(ratio(token(sel, "--green-ink"), token(sel, "--green-soft"))).toBeGreaterThanOrEqual(4.5);
      expect(ratio(token(sel, "--text-2"), token(sel, "--amber-soft"))).toBeGreaterThanOrEqual(4.5);
    });
  }
});

describe("#69 live updates: the cloud Edit form (69a)", () => {
  it("a name you are typing is kept when the model changes elsewhere; removed elsewhere turns Save off", async () => {
    state();
    render(<WorkersCard />);
    const row = screen.getByText("api.groq.com · whisper-large-v3-turbo").closest("li")!;
    fireEvent.click(within(row).getByRole("button", { name: "Edit" }));
    const form = await within(row).findByRole("form", { name: "Edit Groq" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Groq mine" } });
    act(() => setStateForTests({ workers: [mac(), groq({ model: "whisper-large-v3" })] }));
    expect(await within(form).findByText(/Model has a new value\. Your edits are kept\./)).toBeInTheDocument();
    expect(within(form).getByLabelText("Name")).toHaveValue("Groq mine");
    act(() => setStateForTests({ workers: [mac()] }));
    expect(await within(form).findByText(/This worker was removed, so it can't be saved\./)).toBeInTheDocument();
    expect(within(form).getByRole("button", { name: "Save" })).toBeDisabled();
  });
});
