import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { emitChange } from "./changeFeed";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Health, HostInfo, JobDetail, Settings, Variant, WorkerInfo, WorkerModel } from "../api/types";
import { LiveModelSeg, liveModelHint, ModelSelect, ModelsSection, SetupBanner } from "../components/Models";
import { ModelBanner, WorkersCard } from "../components/Workers";
import { healthView } from "../lib/health";
import { modelState } from "../lib/modelState";
import { compareChoices, modelWorker, workerModels } from "../lib/models";
import { alignRows, summarize, wordDiff } from "../lib/compare";
import { ComparePanel } from "../pages/Compare";
import { RecorderProvider } from "../lib/RecorderContext";
import { LiveSession } from "../lib/liveSession";
import { NewTranscription } from "../components/NewTranscription";

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
  act(() => setStateForTests({ host: null, hostStatus: "absent" }));
});

const LV3 = "mlx-community/whisper-large-v3-mlx";
const wk = (o: Partial<WorkerInfo> = {}): WorkerInfo => ({
  id: "wk_mac", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: "••••3e9a", model: null,
  is_default: true, enabled: true, builtin: true, status: "ready", device: "Apple M5 Max", model_line: "Apple M5 Max · large-v3-turbo · MLX fp16",
  latency_ms: 12, last_seen_at: null, ...o,
});
const models = (lv3: Partial<WorkerModel> = {}): WorkerModel[] => [
  { key: "turbo", model_id: "mlx-community/whisper-large-v3-turbo", size_bytes: 1.6e9, installed: true, download: null, live_delay_sec: 4.2 },
  { key: "large-v3", model_id: LV3, size_bytes: 3.1e9, installed: false, download: null, live_delay_sec: null, ...lv3 },
];
const health = (w: Partial<Health["worker"]> = {}, extra: Partial<Health> = {}): Health =>
  ({ status: "healthy", error: null, limits: { max_upload_mb: 2048 }, decoding: "greedy", worker: { online: true, model_present: true, model_loaded: true, model_path: "/m", model_id: "mlx-community/whisper-large-v3-turbo", models: models(), lmstudio: true, models_dir: "~/.lmstudio/models/mlx-community/", ...w }, ...extra }) as unknown as Health;
const settings = (o: Partial<Settings> = {}): Settings =>
  ({ audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto", final_model: "turbo", live_model: "turbo", ...o }) as Settings;
const hostInfo = (o: Partial<HostInfo> = {}): HostInfo => ({
  helper: { online: true, last_seen: null }, os: "Linux", chip: "AMD Ryzen 9", memory_bytes: 32e9, platform: "linux",
  lmstudio: { found: false, path: null }, models: [], existing_env: null,
  gpu: { vendor: "nvidia", name: "NVIDIA GeForce RTX 4070", docker_gpu: true },
  mode: "app-only", worker: { state: "not_set_up", detail: "app-only mode", worker_id: null }, action: null, ...o,
});
/** The CUDA worker (P7): an OpenAI-compatible worker that manages its own models. */
const cuda = (o: Partial<WorkerInfo> = {}): WorkerInfo => ({
  id: "wk_cuda", name: "4070 CUDA", kind: "openai_compatible", url: "http://host.docker.internal:9000/v1", has_token: false, token_hint: null,
  model: null, is_default: true, enabled: true, builtin: false, status: "ready", device: "cuda", model_line: "cuda · large-v3-turbo",
  latency_ms: 8, last_seen_at: null, models_capable: true, ...o,
});
/** The CUDA worker's own model ids (1.6 / 3.1 GB, one resident at a time). */
const cudaModels = (lv3: Partial<WorkerModel> = {}): WorkerModel[] => [
  { key: "turbo", model_id: "large-v3-turbo", name: "whisper-large-v3-turbo", size_bytes: 1.621e9, installed: true, loaded: false, download: null, live_delay_sec: 4.2 },
  { key: "large-v3", model_id: "large-v3", name: "whisper-large-v3", size_bytes: 3.090e9, installed: false, loaded: false, download: null, live_delay_sec: null, ...lv3 },
];
const cudaHealth = (w: Partial<Health["worker"]> = {}, extra: Partial<Health> = {}) =>
  health({ lmstudio: false, models_dir: "/models", models: cudaModels(), ...w }, extra);

describe("models state", () => {
  it("derives both models, also from a pre-P3.7 health", () => {
    expect(workerModels(health()).map((m) => [m.key, m.installed])).toEqual([["turbo", true], ["large-v3", false]]);
    const legacy = workerModels(health({ models: undefined, model_present: true }));
    expect(legacy.map((m) => [m.key, m.installed])).toEqual([["turbo", true], ["large-v3", false]]);
  });
  it("a Large-v3 download doesn't make the app look like its model is downloading", () => {
    const h = health({ download: { status: "running", bytes: 1, total: 3, error: null, model_id: LV3 } });
    expect(modelState(h).kind).toBe("ok");
    expect(healthView(h, null).label).toBe("Healthy");
  });
});

describe("System → Models", () => {
  it("shows rows, folder, defaults disabled until installed, and downloads Large-v3 into the This Mac worker", async () => {
    act(() => setStateForTests({ host: hostInfo({ platform: "darwin", os: "macOS", gpu: null }), workers: [wk()], health: health(), settings: settings() }));
    const dl = vi.spyOn(api, "downloadModel").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(health());
    render(<ModelsSection />);
    expect(screen.getByText("~/.lmstudio/models/mlx-community/")).toBeInTheDocument();
    expect(screen.getByText(/live ~4 s behind \(measured\)/)).toBeInTheDocument();
    const finals = within(screen.getByRole("group", { name: "Final transcripts:" }));
    expect(finals.getByRole("radio", { name: "Large-v3" })).toBeDisabled();
    expect(within(screen.getByRole("group", { name: "Live:" })).getByRole("radio", { name: "Large-v3" })).toBeDisabled();
    expect(screen.getAllByText("download Large-v3 first")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: /^Download$/ }));
    await waitFor(() => expect(dl).toHaveBeenCalledWith("wk_mac", LV3));
  });
  it("download progress with Cancel; App models folder without LM Studio", async () => {
    act(() => setStateForTests({ workers: [wk()], health: health({ lmstudio: false, models_dir: null, models: models({ download: { status: "running", bytes: 1.271e9, total: 3.1e9, error: null } }) }), settings: settings() }));
    const cancel = vi.spyOn(api, "cancelDownload").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(health());
    render(<ModelsSection />);
    expect(screen.getByText(/App models folder:/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Large-v3 download" })).toHaveAttribute("aria-valuenow", "41");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith("wk_mac"));
  });
  it("with Large-v3 installed, both defaults can be set (Live is selectable too)", async () => {
    act(() => setStateForTests({ workers: [wk()], health: health({ models: models({ installed: true, live_delay_sec: 8.6 }) }), settings: settings() }));
    const save = vi.spyOn(api, "saveSettings").mockImplementation(async (p) => settings(p));
    render(<ModelsSection />);
    fireEvent.click(within(screen.getByRole("group", { name: "Live:" })).getByRole("radio", { name: "Large-v3" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ live_model: "large-v3" }));
    fireEvent.click(within(screen.getByRole("group", { name: "Final transcripts:" })).getByRole("radio", { name: "Large-v3" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ final_model: "large-v3" }));
    expect(screen.getByText(/live ~9 s behind/)).toBeInTheDocument();
  });
  it("Linux: lists both models, the worker cache path, and downloads through the CUDA worker", async () => {
    act(() => setStateForTests({
      host: hostInfo(), workers: [cuda()], settings: settings({ final_model: "large-v3", live_model: "turbo" }),
      health: cudaHealth(),
    }));
    const dl = vi.spyOn(api, "downloadModel").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    render(<ModelsSection />);
    expect(screen.getByText("Models")).toBeInTheDocument();
    expect(screen.getByText("worker/cuda/models")).toBeInTheDocument();
    expect(screen.getByText("/models")).toBeInTheDocument();
    expect(screen.getByText("whisper-large-v3-turbo")).toBeInTheDocument();
    expect(screen.getByText("whisper-large-v3")).toBeInTheDocument();
    expect(screen.getByText("1.6 GB")).toBeInTheDocument();
    expect(screen.getByText("3.1 GB")).toBeInTheDocument();
    expect(screen.getByText("Live")).toBeInTheDocument();
    expect(screen.getByText("not downloaded")).toBeInTheDocument();
    expect(screen.getByText(/Only one model stays in VRAM/)).toBeInTheDocument();
    expect(screen.queryByText(/App models folder:|Saved to/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Download$/ }));
    await waitFor(() => expect(dl).toHaveBeenCalledWith("wk_cuda", "large-v3"));
  });
  it("Linux: download progress with Cancel, the in-VRAM chip, and a failure that offers Retry", async () => {
    act(() => setStateForTests({
      host: hostInfo(), workers: [cuda()], settings: settings({ final_model: "large-v3" }),
      health: cudaHealth({ models: cudaModels({ download: { status: "running", bytes: 1.271e9, total: 3.1e9, error: null, model_id: "large-v3" } }) }),
    }));
    const cancel = vi.spyOn(api, "cancelDownload").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    const { unmount } = render(<ModelsSection />);
    expect(screen.getByRole("progressbar", { name: "Large-v3 download" })).toHaveAttribute("aria-valuenow", "41");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith("wk_cuda"));
    unmount();
    act(() => setStateForTests({ health: cudaHealth({ models: cudaModels({ download: { status: "failed", bytes: 1.9e9, total: 3.1e9, error: "connection reset", model_id: "large-v3" } }) }) }));
    render(<ModelsSection />);
    expect(screen.getByText("Download failed: connection reset")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Retry download/ })).toBeInTheDocument();
  });
  it("Linux: the in-VRAM chip follows the worker, and only a real VRAM error gets the amber block", () => {
    act(() => setStateForTests({
      host: hostInfo(), workers: [cuda()], settings: settings({ final_model: "large-v3" }),
      health: cudaHealth({ models: cudaModels({ installed: true, loaded: true }) }),
    }));
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    const { unmount } = render(<ModelsSection />);
    expect(screen.getByText("in VRAM")).toBeInTheDocument();
    unmount();
    act(() => setStateForTests({
      health: cudaHealth({ models: cudaModels({ download: { status: "failed", bytes: 0, total: 3.1e9, error: "not enough VRAM: 4200 MB needed, 3050 MB free", model_id: "large-v3" } }) }),
    }));
    render(<ModelsSection />);
    expect(screen.getByText(/Not enough VRAM to load Large-v3\./)).toBeInTheDocument();
    expect(screen.getByText(/not enough VRAM: 4200 MB needed/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.queryByText(/Download failed:/)).not.toBeInTheDocument();
  });
  it("Linux: with Large-v3 installed both defaults can be set", async () => {
    act(() => setStateForTests({
      host: hostInfo(), workers: [cuda()], settings: settings({ final_model: "large-v3", live_model: "turbo" }),
      health: cudaHealth({ models: cudaModels({ installed: true }) }),
    }));
    const save = vi.spyOn(api, "saveSettings").mockImplementation(async (p) => settings(p));
    render(<ModelsSection />);
    expect(screen.getByText("Final")).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("group", { name: "Live:" })).getByRole("radio", { name: "Large-v3" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ live_model: "large-v3" }));
  });
});

describe("Transcribe: Model select and Live model", () => {
  it("Large-v3 is disabled until downloaded", () => {
    act(() => setStateForTests({ health: health(), settings: settings() }));
    const { rerender } = render(<ModelSelect value="" onChange={() => {}} />);
    const sel = screen.getByRole("combobox", { name: "Model" });
    expect(within(sel).getByRole("option", { name: "Default · Turbo" })).toBeInTheDocument();
    expect(within(sel).getByRole("option", { name: /Large-v3 \(more accurate\) · not downloaded/ })).toBeDisabled();
    act(() => setStateForTests({ health: health({ models: models({ installed: true }) }) }));
    rerender(<ModelSelect value="" onChange={() => {}} />);
    expect(within(sel).getByRole("option", { name: "Large-v3 (more accurate)" })).not.toBeDisabled();
  });
  it("Linux: the Model select shows for a worker that manages models (CUDA), with the worker's own state", () => {
    act(() => setStateForTests({
      host: hostInfo(),
      workers: [cuda()],
      health: cudaHealth(), settings: settings({ final_model: "large-v3" }),
    }));
    render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
    fireEvent.click(screen.getByRole("button", { name: /^Options/ })); // 52d: settings are behind Options
    const model = screen.getByRole("combobox", { name: "Model" });
    expect(within(model).getByRole("option", { name: "Default · Large-v3" })).toBeInTheDocument();
    expect(within(model).getByRole("option", { name: "Turbo (fast)" })).not.toBeDisabled();
    expect(within(model).getByRole("option", { name: /Large-v3 \(more accurate\) · not downloaded/ })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "Worker" })).toHaveDisplayValue("Default · 4070 CUDA");
  });
  it("Linux: a plain OpenAI-compatible worker keeps the Model select hidden", () => {
    act(() => setStateForTests({
      host: hostInfo(),
      workers: [cuda({ models_capable: false })],
      health: health(), settings: settings(),
    }));
    render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
    fireEvent.click(screen.getByRole("button", { name: /^Options/ })); // 52d: settings are behind Options
    expect(screen.queryByRole("combobox", { name: "Model" })).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Worker" })).toBeInTheDocument();
  });
  it("Live hint: measured delays, the words before any measurement, and a missing Large-v3", () => {
    const withDelays = (turbo: number | null, large: number | null, installed = true) =>
      workerModels(cudaHealth({ models: [
        { key: "turbo", model_id: "large-v3-turbo", size_bytes: 1.621e9, installed, live_delay_sec: turbo },
        { key: "large-v3", model_id: "large-v3", size_bytes: 3.090e9, installed, live_delay_sec: large },
      ] }));
    expect(liveModelHint(withDelays(4.2, 7))).toBe("Turbo ~4 s behind · Large-v3 ~7 s behind (measured)");
    expect(liveModelHint(withDelays(null, null))).toBe("Turbo: shortest delay · Large-v3: better text, more delay");
    expect(liveModelHint(withDelays(null, null, false))).toBe("Turbo: shortest delay · download Large-v3 (3.1 GB) in System → Models");
    // a measured Turbo delay survives the download hint (it is real data, not a guess)
    const missing = workerModels(cudaHealth({ models: [
      { key: "turbo", model_id: "large-v3-turbo", size_bytes: 1.621e9, installed: true, live_delay_sec: 4.2 },
      { key: "large-v3", model_id: "large-v3", size_bytes: 3.090e9, installed: false, live_delay_sec: null },
    ] }));
    expect(liveModelHint(missing)).toBe("Turbo ~4 s behind · download Large-v3 (3.1 GB) in System → Models");
  });
  it("Live model row: Turbo / Large-v3, remembered", () => {
    localStorage.setItem("liveOn", "on");
    act(() => setStateForTests({ health: health({ models: models({ installed: true }) }), settings: settings() }));
    render(<RecorderProvider confirmFn={() => true}><LiveModelSeg /></RecorderProvider>);
    const lv = screen.getByRole("button", { name: "Large-v3" });
    expect(screen.getByRole("button", { name: "Turbo" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(lv);
    expect(lv).toHaveAttribute("aria-pressed", "true");
    expect(localStorage.getItem("liveModel")).toBe("large-v3");
  });
  it("the live session sends the chosen model", async () => {
    const fetchFn = vi.fn(async () => new Response(JSON.stringify({ session_id: "s1" }), { status: 201 })) as unknown as typeof fetch;
    const s = new LiveSession({ channels: 1, language: "auto", prompt: "", workerId: null, model: "large-v3" }, () => 0, fetchFn);
    await s.start();
    expect(JSON.parse((fetchFn as any).mock.calls[0][1].body)).toMatchObject({ model: "large-v3" });
    await s.end();
  });
});

describe("setup missing and model missing", () => {
  it("shows the 3 steps with Copy command; status reads Setup needed; This Mac row reads not set up", () => {
    const h = health({ setup: "missing", online: false }, { status: "worker_offline", error: "worker_not_setup" });
    act(() => setStateForTests({ health: h, workers: [wk()], routing: { fallback: "next_ready" } }));
    expect(healthView(h, null)).toMatchObject({ label: "Setup needed", tone: "warn" });
    render(<><SetupBanner /><WorkersCard /></>);
    expect(screen.getByText("Worker not set up on this Mac")).toBeInTheDocument();
    expect(screen.getByText("make setup-worker")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Copy command/ })).toBeInTheDocument();
    expect(screen.getByText("Not set up", { selector: ".schip" })).toBeInTheDocument(); // #71-3 chip words
    expect(screen.getByText("run make setup-worker")).toBeInTheDocument();
  });
  it("Linux: the Mac setup banner stays away", () => {
    const h = health({ setup: "missing", online: false }, { status: "worker_offline", error: "worker_not_setup" });
    act(() => setStateForTests({ host: hostInfo(), health: h, workers: [wk()] }));
    const { container } = render(<SetupBanner />);
    expect(container).toBeEmptyDOMElement();
  });
  it("macOS: the Mac setup banner still shows", () => {
    const h = health({ setup: "missing", online: false }, { status: "worker_offline", error: "worker_not_setup" });
    act(() => setStateForTests({ host: hostInfo({ platform: "darwin", os: "macOS", gpu: null }), health: h, workers: [wk()] }));
    render(<SetupBanner />);
    expect(screen.getByText("Worker not set up on this Mac")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Copy command/ })).toBeInTheDocument();
  });
  it("model-missing banner lists both models with Turbo recommended", async () => {
    act(() => setStateForTests({ workers: [wk({ status: "model_missing" })], health: health({ model_present: false, models: models().map((m) => ({ ...m, installed: false })) }) }));
    const dl = vi.spyOn(api, "downloadModel").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(health());
    render(<ModelBanner />);
    expect(screen.getByText("recommended")).toBeInTheDocument();
    expect(screen.getByText("whisper-large-v3")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Download Large-v3" }));
    await waitFor(() => expect(dl).toHaveBeenCalledWith("wk_mac", LV3));
  });
});

describe("31d: missing Large-v3 on the CUDA worker", () => {
  const linux = (w: Partial<Health["worker"]> = {}, s: Partial<Settings> = {}) =>
    act(() => setStateForTests({
      host: hostInfo(), workers: [cuda()], routing: { fallback: "next_ready" },
      health: cudaHealth(w), settings: settings({ final_model: "large-v3", live_model: "turbo", ...s }),
    }));

  it("names the model that is missing and downloads it through the CUDA worker", async () => {
    linux();
    const dl = vi.spyOn(api, "downloadModel").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    render(<ModelBanner />);
    expect(screen.getByText("Large-v3 isn't downloaded on this machine")).toBeInTheDocument();
    expect(screen.getByText("Turbo keeps working until it's here — 3.1 GB.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Download Large-v3" }));
    await waitFor(() => expect(dl).toHaveBeenCalledWith("wk_cuda", "large-v3"));
  });
  it("shows progress with Cancel while downloading", async () => {
    linux({ models: cudaModels({ download: { status: "running", bytes: 1.271e9, total: 3.1e9, error: null, model_id: "large-v3" } }) });
    const cancel = vi.spyOn(api, "cancelDownload").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    render(<ModelBanner />);
    expect(screen.getByText("Downloading Large-v3")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Large-v3 download" })).toHaveAttribute("aria-valuenow", "41");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith("wk_cuda"));
  });
  it("offers Retry after a failure and Download again after a cancel, and goes away once installed", () => {
    linux({ models: cudaModels({ download: { status: "failed", bytes: 1.9e9, total: 3.1e9, error: "connection reset", model_id: "large-v3" } }) });
    const { unmount } = render(<ModelBanner />);
    expect(screen.getByText("Large-v3 download failed")).toBeInTheDocument();
    expect(screen.getByText("connection reset. Turbo keeps working.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Retry download/ })).toBeInTheDocument();
    unmount();
    linux({ models: cudaModels({ download: { status: "cancelled", bytes: 0, total: 3.1e9, error: null, model_id: "large-v3" } }) });
    render(<ModelBanner />);
    expect(screen.getByText("Large-v3 download cancelled")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download Large-v3 again" })).toBeInTheDocument();
  });
  it("stays away when Large-v3 is installed or nothing is configured to use it", () => {
    linux({ models: cudaModels({ installed: true, loaded: true }) });
    const { container } = render(<ModelBanner />);
    expect(container).toBeEmptyDOMElement();
    linux({}, { final_model: "turbo", live_model: "turbo" });
    const second = render(<ModelBanner />);
    expect(second.container).toBeEmptyDOMElement();
  });
  it("appears inline under the CUDA worker row, and only there", () => {
    linux();
    render(<WorkersCard />);
    expect(screen.getByText("Large-v3 isn't downloaded on this machine")).toBeInTheDocument();
    expect(screen.getByText("Turbo keeps working · 3.1 GB")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download Large-v3" })).toBeInTheDocument();
  });
});

describe("31a–31d review fixes", () => {
  /** What /api/workers really returns on Linux: the builtin "This Mac" row is still there, switched off. */
  const mac = (o: Partial<WorkerInfo> = {}) => wk({ is_default: false, enabled: false, status: "offline", ...o });

  it("downloads through the enabled worker when the disabled builtin row comes first", async () => {
    expect(modelWorker([mac(), cuda()])?.id).toBe("wk_cuda");
    expect(modelWorker([mac({ is_default: true }), cuda({ is_default: false })])?.id).toBe("wk_cuda");
    act(() => setStateForTests({
      host: hostInfo(), workers: [mac(), cuda()], settings: settings({ final_model: "large-v3", live_model: "turbo" }),
      health: cudaHealth(),
    }));
    const dl = vi.spyOn(api, "downloadModel").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    render(<ModelsSection />);
    fireEvent.click(screen.getByRole("button", { name: /^Download$/ }));
    await waitFor(() => expect(dl).toHaveBeenCalledWith("wk_cuda", "large-v3"));
  });

  it("the Mac keeps the builtin native worker as the download target", () => {
    expect(modelWorker([wk(), cuda({ is_default: false })])?.id).toBe("wk_mac");
  });

  it("Linux with a plain OpenAI-compatible default: no CUDA banner, no Download button", () => {
    const plain = cuda({ id: "wk_oai", name: "OpenAI server", models_capable: false, models: null });
    act(() => setStateForTests({
      host: hostInfo(), workers: [mac(), plain], routing: { fallback: "next_ready" },
      // a plain server lists no models: only its own model, and that one is present
      health: health({ model_present: true, models: undefined }), settings: settings({ final_model: "large-v3" }),
    }));
    const { container } = render(<ModelBanner />);
    expect(container).toBeEmptyDOMElement();
    expect(screen.queryByText(/isn't downloaded on this machine/)).not.toBeInTheDocument();
    render(<WorkersCard />);
    expect(screen.queryByRole("button", { name: /Download/ })).not.toBeInTheDocument();
  });

  it("while the host helper hasn't answered ('unknown') the CUDA banner waits, then appears on Linux", () => {
    act(() => setStateForTests({
      host: hostInfo({ platform: "unknown", os: null, gpu: null }), workers: [mac(), cuda()],
      settings: settings({ final_model: "large-v3", live_model: "turbo" }), health: cudaHealth(),
    }));
    const { container } = render(<ModelBanner />);
    expect(container).toBeEmptyDOMElement();
    expect(screen.queryByText(/isn't downloaded on this machine/)).not.toBeInTheDocument();
    act(() => setStateForTests({ host: hostInfo() }));
    expect(screen.getByText("Large-v3 isn't downloaded on this machine")).toBeInTheDocument();
  });

  it("Turbo used for both Live and Final reads Live · Final", () => {
    act(() => setStateForTests({
      host: hostInfo(), workers: [mac(), cuda()], settings: settings({ final_model: "turbo", live_model: "turbo" }),
      health: cudaHealth(),
    }));
    render(<ModelsSection />);
    expect(screen.getByText("Live · Final")).toBeInTheDocument();
    expect(screen.queryByText("Final")).not.toBeInTheDocument();
    expect(screen.queryByText("Live")).not.toBeInTheDocument();
  });
});

describe("compare", () => {
  it("word diff, time alignment and summary", () => {
    expect(wordDiff("Send it to Omer and Sarah.", "Send it to Omar and Sara.").a.filter((t) => t.diff).map((t) => t.w)).toEqual(["Omer", "Sarah."]);
    const rows = alignRows(
      [{ idx: 0, start: 0, end: 4, text: "Okay with Rhanya." }, { idx: 1, start: 4, end: 8, text: "Same line." }],
      [{ idx: 0, start: 0, end: 2, text: "Okay" }, { idx: 1, start: 2, end: 4, text: "with Rania." }, { idx: 2, start: 4.2, end: 8, text: "Same line." }],
    );
    expect(rows.map((r) => [r.b, r.same])).toEqual([["Okay with Rania.", false], ["Same line.", true]]);
    expect(summarize(rows)).toMatchObject({ names: [["Rhanya", "Rania"]], rowsDiffer: 1 });
  });

  const job = (o: Partial<JobDetail> = {}): JobDetail =>
    ({ id: "j1", filename: "conversation.m4a", status: "done", audio_sec: 60, speed_x: 38, processing_sec: 41, model: "turbo", language: "ar", audio_available: true,
      segments: [{ idx: 0, start: 0, end: 3, text: "Send it to Omer." }, { idx: 1, start: 3, end: 6, text: "طيب خلينا نبدأ بالأسعار." }], ...o }) as JobDetail;
  const variant = (o: Partial<Variant> = {}): Variant =>
    ({ model: "large-v3", status: "done", progress: 1, eta_sec: null, processing_sec: 130, speed_x: 12, error: null,
      segments: [{ idx: 0, start: 0, end: 3, text: "Send it to Omar." }, { idx: 1, start: 3, end: 6, text: "طيب خلينا نبدأ بالأسعار." }], ...o });

  it("side by side with summary, Only differences, RTL, and Use Large-v3", async () => {
    act(() => setStateForTests({ details: { j1: job() }, health: health({ models: models({ installed: true }) }), settings: settings() }));
    vi.spyOn(api, "variants").mockResolvedValue({ variants: [variant()] });
    const use = vi.spyOn(api, "useVariant").mockResolvedValue(job({ model: "large-v3" }));
    vi.spyOn(api, "job").mockResolvedValue(job({ model: "large-v3" }));
    render(<ComparePanel jobId="j1" />);
    expect(await screen.findByText(/of words differ/)).toBeInTheDocument();
    expect(screen.getByText("2 min 10 s")).toBeInTheDocument();
    expect(screen.getAllByRole("row")).toHaveLength(3); // header + 2
    const ps = [...document.querySelectorAll(".crow p")];
    const ar = ps.filter((p) => p.textContent === "طيب خلينا نبدأ بالأسعار.");
    expect(ar).toHaveLength(2);
    ar.forEach((p) => expect(p).toHaveAttribute("dir", "rtl"));
    expect(ps.find((p) => p.textContent === "Send it to Omer.")).toHaveAttribute("dir", "auto");
    fireEvent.click(screen.getByRole("button", { name: /Only differences/ }));
    expect(screen.getAllByRole("row")).toHaveLength(2);
    expect(screen.getByText("Omer.").tagName).toBe("DEL");
    expect(screen.getByText("Omar.").tagName).toBe("INS");
    fireEvent.click(screen.getByRole("button", { name: "Use Large-v3 transcript" }));
    await waitFor(() => expect(use).toHaveBeenCalledWith("j1", "large-v3"));
  });
  it("progress while the comparison runs, and Keep discards the variant", async () => {
    act(() => setStateForTests({ details: { j1: job() }, health: health({ models: models({ installed: true }) }), settings: settings() }));
    const list = vi.spyOn(api, "variants").mockResolvedValue({ variants: [variant({ status: "running", progress: 0.41, segments: undefined, eta_sec: 80 })] });
    render(<ComparePanel jobId="j1" />);
    expect(await screen.findByText(/Transcribing with Large-v3/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "41");
    list.mockResolvedValue({ variants: [] });
    const del = vi.spyOn(api, "discardVariant").mockResolvedValue(undefined);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(del).toHaveBeenCalledWith("j1", "large-v3"));
    expect(await screen.findByRole("button", { name: "Run Large-v3" })).toBeInTheDocument();
  });
});

describe("52c: Compare models is a tab of the transcript, not a toolbar menu (was P3.7)", () => {
  const doneJob = (o: Partial<JobDetail> = {}): JobDetail =>
    ({
      id: "j1", filename: "conversation.m4a", status: "done", audio_sec: 60, speed_x: 38, processing_sec: 41, model: "turbo",
      language: "ar", audio_available: true, segment_count: 1, created_at: new Date().toISOString(), finished_at: new Date().toISOString(),
      segments: [{ idx: 0, start: 0, end: 3, text: "Send it to Omer." }], documents: { status: "none", error: null, files: [] }, ...o,
    }) as JobDetail;

  const panel = (job: JobDetail) => {
    act(() => setStateForTests({ details: { j1: job } }));
    return render(<ComparePanel jobId="j1" />);
  };

  it("on the CUDA worker (openai_compatible + models_capable) it offers the other model and runs it", async () => {
    act(() => setStateForTests({ workers: [cuda()], health: cudaHealth({ models: cudaModels({ installed: true }) }), settings: settings() }));
    const startSpy = vi.spyOn(api, "startVariant").mockResolvedValue({ model: "large-v3", status: "queued", progress: 0, segments: null, error: null } as never);
    panel(doneJob({ worker_id: "wk_cuda" }));
    const run = await screen.findByRole("button", { name: /Run Large-v3/ });
    fireEvent.click(run);
    await waitFor(() => expect(startSpy).toHaveBeenCalledWith("j1", "large-v3"));
  });

  it("run=1 starts exactly one comparison and is stripped, so a remount starts no second (52)", async () => {
    act(() => setStateForTests({ workers: [cuda()], health: cudaHealth({ models: cudaModels({ installed: true }) }), settings: settings(), details: { j1: doneJob({ worker_id: "wk_cuda" }) } }));
    const startSpy = vi.spyOn(api, "startVariant").mockResolvedValue({ model: "large-v3", status: "queued", progress: 0, segments: null, error: null } as never);
    const listSpy = vi.spyOn(api, "variants").mockResolvedValue({ variants: [] });
    window.history.replaceState(null, "", "#/job/j1?tab=compare&run=1");

    const first = render(<ComparePanel jobId="j1" />);
    await waitFor(() => expect(startSpy).toHaveBeenCalledTimes(1));
    expect(startSpy).toHaveBeenCalledWith("j1", "large-v3");
    // the flag is one-shot: the address bar keeps the tab, not the request
    expect(window.location.hash).toBe("#/job/j1?tab=compare");
    first.unmount();

    // a remount (or a reload/share of the URL) has no run=1 any more, and the queue is empty again
    render(<ComparePanel jobId="j1" />);
    await waitFor(() => expect(listSpy.mock.calls.length).toBeGreaterThan(1));
    expect(startSpy).toHaveBeenCalledTimes(1);
  });

  it("a plain OpenAI-compatible server says why it can't compare (it picks its own model)", async () => {
    act(() => setStateForTests({ workers: [cuda({ id: "wk_oai", kind: "openai_compatible", models_capable: false })], health: cudaHealth(), settings: settings() }));
    panel(doneJob({ worker_id: "wk_oai" }));
    expect(await screen.findByText(/picks its own model for every job/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Run / })).toBeNull();
  });

  it("points at System → Models when Large-v3 isn't installed, and says why with no audio", async () => {
    act(() => setStateForTests({ workers: [cuda()], health: cudaHealth(), settings: settings() }));
    const r = panel(doneJob({ worker_id: "wk_cuda" }));
    expect(await screen.findByRole("link", { name: "Open System → Models" })).toHaveAttribute("href", "#/system?tab=models");
    r.unmount();
    act(() => setStateForTests({ health: cudaHealth({ models: cudaModels({ installed: true }) }) }));
    panel(doneJob({ worker_id: "wk_cuda", audio_available: false }));
    expect(await screen.findByText(/audio for this recording was deleted/)).toBeInTheDocument();
  });
});

/**
 * 26 Oct 2026: the live app said "model idle" with no way to release or delete a model. Each row now offers
 * Unload (resident) or Remove from disk (installed), using the worker's own `disk_mb` / `can_remove` /
 * `remove_reason` (#48) — never an estimate, and never on the Mac (LM Studio owns those files).
 */
describe("26 Oct: Unload and Remove from disk on the model rows", () => {
  /** Two installed rows as the CUDA worker reports them, with #48's remove keys. */
  const installedRows = (o: Partial<WorkerModel> = {}): WorkerModel[] => [
    { key: "turbo", model_id: "large-v3-turbo", name: "whisper-large-v3-turbo", size_bytes: 1.621e9, installed: true, loaded: true,
      download: null, live_delay_sec: 4.2, disk_mb: 1546, can_remove: false, remove_reason: "In use — it unloads after 5 minutes idle." },
    { key: "large-v3", model_id: "large-v3", name: "whisper-large-v3", size_bytes: 3.09e9, installed: true, loaded: false,
      download: null, live_delay_sec: null, disk_mb: 2948, can_remove: true, remove_reason: null, ...o },
  ];
  const linux = (models: WorkerModel[], extra: Partial<Health["worker"]> = {}) =>
    act(() => setStateForTests({
      host: hostInfo(), workers: [cuda()], settings: settings({ final_model: "turbo", live_model: "turbo" }),
      health: cudaHealth({ models, ...extra }),
    }));

  it("resident row shows Unload, installed row shows Remove from disk, and neither shows the other", () => {
    linux(installedRows());
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    render(<ModelsSection />);
    expect(screen.getByRole("button", { name: "Unload Turbo" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove from disk — Large-v3" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove from disk — Turbo" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Unload Large-v3" })).toBeNull();
  });

  it("Unload calls the worker's per-model route, then the row follows health", async () => {
    linux(installedRows());
    const unload = vi.spyOn(api, "unloadWorkerModel").mockResolvedValue({ ok: true, unloaded: "large-v3-turbo", was_loaded: true, freed_mb: 1546 });
    // The worker released it: the next health answer has it installed but not resident.
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth({
      models: installedRows().map((m) => (m.key === "turbo" ? { ...m, loaded: false, can_remove: true, remove_reason: null } : m)),
    }));
    render(<ModelsSection />);
    fireEvent.click(screen.getByRole("button", { name: "Unload Turbo" }));
    await waitFor(() => expect(unload).toHaveBeenCalledWith("wk_cuda", "large-v3-turbo"));
    expect(await screen.findByText("Unloaded — 1.6 GB freed.")).toBeInTheDocument();
    // No longer resident: the row offers Remove from disk instead of Unload.
    expect(await screen.findByRole("button", { name: "Remove from disk — Turbo" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Unload Turbo" })).toBeNull();
  });

  it("Remove from disk confirms with the row's own size, then deletes through the worker and says what was freed", async () => {
    linux(installedRows());
    const remove = vi.spyOn(api, "removeWorkerModel").mockResolvedValue({ ok: true, removed: "large-v3", freed_mb: 2948, freed_bytes: 3.09e9 });
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth({
      models: installedRows({ installed: false, can_remove: false, remove_reason: null }),
    }));
    render(<ModelsSection />);
    fireEvent.click(screen.getByRole("button", { name: "Remove from disk — Large-v3" }));
    const dialog = screen.getByRole("alertdialog", { name: "Remove whisper-large-v3 from disk?" });
    expect(dialog).toHaveTextContent("Frees 3.1 GB. Recordings and transcripts are not touched.");
    expect(remove).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("wk_cuda", "large-v3"));
    expect(await screen.findByText("Removed — 3.1 GB freed.")).toBeInTheDocument();
    // The row flips to not downloaded, with the Download button back.
    expect(await screen.findByText("not downloaded")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Download$/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove from disk — Large-v3" })).toBeNull();
  });

  it("Cancel (or Escape) closes the confirm and deletes nothing", () => {
    linux(installedRows());
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    const remove = vi.spyOn(api, "removeWorkerModel").mockResolvedValue({});
    render(<ModelsSection />);
    fireEvent.click(screen.getByRole("button", { name: "Remove from disk — Large-v3" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    // Keyboard: Escape closes it too, and still nothing is sent.
    fireEvent.click(screen.getByRole("button", { name: "Remove from disk — Large-v3" }));
    fireEvent.keyDown(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Cancel" }), { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(remove).not.toHaveBeenCalled();
  });

  it("a row the worker says cannot be removed is disabled and shows the worker's own reason", () => {
    linux(installedRows({ can_remove: false, remove_reason: "The GPU is transcribing — models can't be removed until the job finishes." }));
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    render(<ModelsSection />);
    expect(screen.getByRole("button", { name: "Remove from disk — Large-v3" })).toBeDisabled();
    expect(screen.getByText("The GPU is transcribing — models can't be removed until the job finishes.")).toBeInTheDocument();
  });

  it("a 409 shows the worker's sentence in the row, and nothing was removed", async () => {
    linux(installedRows());
    vi.spyOn(api, "removeWorkerModel").mockRejectedValue(new ApiError(409, "In use — it unloads after 5 minutes idle."));
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth({ models: installedRows() }));
    render(<ModelsSection />);
    fireEvent.click(screen.getByRole("button", { name: "Remove from disk — Large-v3" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Remove" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("In use — it unloads after 5 minutes idle.");
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Remove from disk — Large-v3" })).toBeInTheDocument();
  });

  it("while a row downloads there is only Cancel — no Unload, no Remove", () => {
    linux([
      { ...installedRows()[0], loaded: false, can_remove: false, download: { status: "running", bytes: 1, total: 2, error: null, model_id: "large-v3-turbo" } },
      installedRows({ installed: false })[1],
    ]);
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    render(<ModelsSection />);
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Unload Turbo" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Remove .* from disk$/ })).toBeNull();
  });

  it("the Mac (native worker) has no Unload or Remove, only the LM Studio line", () => {
    act(() => setStateForTests({
      host: hostInfo({ platform: "darwin", os: "macOS", gpu: null }),
      workers: [wk()], settings: settings(),
      health: health({ models: models({ installed: true, loaded: true }) }),
    }));
    vi.spyOn(api, "health").mockResolvedValue(health({ models: models({ installed: true, loaded: true }) }));
    render(<ModelsSection />);
    expect(screen.queryByRole("button", { name: /^Unload / })).toBeNull();
    expect(screen.queryByRole("button", { name: /Remove .* from disk/ })).toBeNull();
    expect(screen.getByText("Managed by LM Studio · cloud models are set on their worker row.")).toBeInTheDocument(); // #71-5 one footnote line
  });
});

describe("#69 live updates: Models", () => {
  it("a models change (downloaded on another device) re-reads health + workers and the row turns installed", async () => {
    act(() => setStateForTests({ host: hostInfo({ platform: "darwin", os: "macOS", gpu: null }), workers: [wk()], health: health(), settings: settings() }));
    const h = vi.spyOn(api, "health").mockResolvedValue(health({ models: models({ installed: true }) }));
    const w = vi.spyOn(api, "workers").mockResolvedValue({ workers: [wk()], routing: { fallback: "next_ready" } });
    render(<ModelsSection />);
    expect(within(screen.getByRole("group", { name: "Final transcripts:" })).getByRole("radio", { name: "Large-v3" })).toBeDisabled();
    emitChange("models");
    await waitFor(() => expect(within(screen.getByRole("group", { name: "Final transcripts:" })).getByRole("radio", { name: "Large-v3" })).not.toBeDisabled());
    expect(h).toHaveBeenCalled();
    expect(w).toHaveBeenCalled();
  });
});

describe("#93: Cohere Transcribe 2", () => {
  const coRow = (present: boolean) => ({ id: "cohere-transcribe-2", name: "cohere-transcribe-2", present, loaded: false, size_bytes: 2.3e9, default: false, downloadable: true });
  const linux = (rows: WorkerInfo["models"]) =>
    act(() => setStateForTests({ host: hostInfo(), workers: [cuda({ models: rows })], health: cudaHealth(), settings: settings() }));

  it("a row only when the worker lists it, after the others; no Final/Live radio when not listed", () => {
    expect(workerModels(cudaHealth(), [cuda()]).some((m) => m.key === "cohere")).toBe(false);
    linux([coRow(false)]);
    render(<ModelsSection />);
    expect(screen.getByText("cohere-transcribe-2")).toBeInTheDocument();
    expect(screen.getByText("Cohere · Apache-2.0")).toBeInTheDocument();
    expect(workerModels(cudaHealth(), [cuda({ models: [coRow(false)] })]).at(-1)!.key).toBe("cohere");
  });
  it("Compare offers Cohere when listed; greyed until downloaded", () => {
    const pick = (present: boolean) => compareChoices("turbo", workerModels(cudaHealth(), [cuda({ models: [coRow(present)] })]), { language: "ar" }).find((c) => c.key === "cohere");
    expect(pick(true)).toEqual({ key: "cohere", why: null });
    expect(pick(false)?.why).toBe("not downloaded");
    expect(compareChoices("turbo", workerModels(cudaHealth(), [cuda()]), { language: "ar" }).some((c) => c.key === "cohere")).toBe(false);
  });
  it("not listed: no Cohere radio for Final or Live", () => {
    linux([]);
    render(<ModelsSection />);
    expect(within(screen.getByRole("group", { name: "Final transcripts:" })).queryByRole("radio", { name: /Cohere/ })).toBeNull();
    expect(within(screen.getByRole("group", { name: "Live:" })).queryByRole("radio", { name: /Cohere/ })).toBeNull();
  });
  it("Final offers Cohere when listed (greyed until downloaded); the routing warning shows only for Final = Cohere", () => {
    linux([coRow(false)]);
    const { unmount } = render(<ModelsSection />);
    expect(within(screen.getByRole("group", { name: "Final transcripts:" })).getByRole("radio", { name: "Cohere Transcribe 2" })).toBeDisabled();
    expect(screen.queryByText(/Dictation and the API use Turbo/)).toBeNull();
    unmount();
    act(() => setStateForTests({ host: hostInfo(), workers: [cuda({ models: [coRow(true)] })], health: cudaHealth(), settings: settings({ final_model: "cohere" }) }));
    render(<ModelsSection />);
    const fin = within(screen.getByRole("group", { name: "Final transcripts:" }));
    expect(fin.getByRole("radio", { name: "Cohere Transcribe 2" })).toBeChecked();
    expect(fin.getByRole("note")).toHaveTextContent("Dictation and the API use Turbo; clips under 4 s use Turbo, translations follow Translate with (System → Text & documents); Auto language needs Turbo downloaded, or jobs are refused.");
    expect(within(screen.getByRole("group", { name: "Live:" })).queryByRole("note")).toBeNull();
  });
  it("Live offers Cohere when listed (greyed until downloaded); its note shows only for Live = Cohere", () => {
    linux([coRow(false)]);
    const { unmount } = render(<ModelsSection />);
    expect(within(screen.getByRole("group", { name: "Live:" })).getByRole("radio", { name: "Cohere Transcribe 2" })).toBeDisabled();
    expect(screen.queryByText(/Live on Cohere/)).toBeNull();
    unmount();
    act(() => setStateForTests({ host: hostInfo(), workers: [cuda({ models: [coRow(true)] })], health: cudaHealth(), settings: settings({ live_model: "cohere" }) }));
    render(<ModelsSection />);
    const live = within(screen.getByRole("group", { name: "Live:" }));
    expect(live.getByRole("radio", { name: "Cohere Transcribe 2" })).toBeChecked();
    expect(live.getByRole("note")).toHaveTextContent("Live on Cohere: the language check and windows under 4 s use Turbo (needs Turbo downloaded); names & terms aren't used.");
    expect(within(screen.getByRole("group", { name: "Final transcripts:" })).queryByRole("note")).toBeNull();
  });
  it("the recorder's Live switch offers Cohere only when listed, greyed until downloaded, and a pick survives a reload", () => {
    localStorage.setItem("liveOn", "on");
    linux([]);
    const { rerender, unmount } = render(<RecorderProvider confirmFn={() => true}><LiveModelSeg /></RecorderProvider>);
    expect(screen.queryByRole("button", { name: /Cohere/ })).toBeNull();
    linux([coRow(false)]);
    rerender(<RecorderProvider confirmFn={() => true}><LiveModelSeg /></RecorderProvider>);
    expect(screen.getByRole("button", { name: "Cohere Transcribe 2" })).toHaveAttribute("title", "Download Cohere Transcribe 2 first (System → Models)");
    expect(screen.getByRole("button", { name: "Cohere Transcribe 2" })).toBeDisabled();
    linux([coRow(true)]);
    rerender(<RecorderProvider confirmFn={() => true}><LiveModelSeg /></RecorderProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Cohere Transcribe 2" }));
    expect(localStorage.getItem("liveModel")).toBe("cohere");
    unmount();
    render(<RecorderProvider confirmFn={() => true}><LiveModelSeg /></RecorderProvider>);
    expect(screen.getByRole("button", { name: "Cohere Transcribe 2" })).toHaveAttribute("aria-pressed", "true");
  });
  it("Final = Cohere: the Model picker's default says so", () => {
    act(() => setStateForTests({ host: hostInfo(), workers: [cuda({ models: [coRow(true)] })], health: cudaHealth(), settings: settings({ final_model: "cohere" }) }));
    render(<ModelSelect value="" onChange={() => {}} />);
    expect(screen.getByRole("option", { name: "Default · Cohere Transcribe 2" })).toBeInTheDocument();
  });
  it("Final = Cohere: the names field is off only where the worker lists Cohere (elsewhere Large-v3 runs)", () => {
    act(() => setStateForTests({ host: hostInfo(), workers: [cuda({ models: [coRow(true)] })], health: cudaHealth(), settings: settings({ final_model: "cohere" }) }));
    const { unmount } = render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
    fireEvent.click(screen.getByRole("button", { name: /^Options/ }));
    expect(screen.getByPlaceholderText("Names & terms — Cohere Transcribe 2 doesn't use them")).toHaveAttribute("readonly");
    unmount();
    act(() => setStateForTests({ host: hostInfo(), workers: [cuda({ models: [] })], health: cudaHealth(), settings: settings({ final_model: "cohere" }) }));
    render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
    fireEvent.click(screen.getByRole("button", { name: /^Options/ }));
    expect(screen.getByPlaceholderText("Names & terms (helps spelling)")).not.toHaveAttribute("readonly");
  });
  it("the Model picker: a Recordings only option, greyed until downloaded, absent when not listed", () => {
    linux([coRow(false)]);
    const { rerender } = render(<ModelSelect value="" onChange={() => {}} />);
    expect(screen.getByRole("option", { name: "Cohere Transcribe 2 (recordings) · not downloaded" })).toBeDisabled();
    expect(screen.getByRole("group", { name: "Recordings only" })).toBeInTheDocument();
    linux([coRow(true)]);
    rerender(<ModelSelect value="" onChange={() => {}} />);
    expect(screen.getByRole("option", { name: "Cohere Transcribe 2 (recordings)" })).not.toBeDisabled();
    linux([]);
    rerender(<ModelSelect value="" onChange={() => {}} />);
    expect(screen.queryByRole("option", { name: /Cohere/ })).toBeNull();
  });
});
