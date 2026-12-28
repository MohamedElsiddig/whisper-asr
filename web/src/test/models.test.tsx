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

const TURBO = "mlx-community/whisper-large-v3-turbo";
const wk = (o: Partial<WorkerInfo> = {}): WorkerInfo => ({
  id: "wk_mac", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: "••••3e9a", model: null,
  is_default: true, enabled: true, builtin: true, status: "ready", device: "Apple M5 Max", model_line: "Apple M5 Max · large-v3-turbo · MLX fp16",
  latency_ms: 12, last_seen_at: null, ...o,
});
/** Large-v3 and Parakeet were retired (owner, 28 Dec): the Mac runs Turbo only. */
const models = (t: Partial<WorkerModel> = {}): WorkerModel[] => [
  { key: "turbo", model_id: TURBO, size_bytes: 1.6e9, installed: true, download: null, live_delay_sec: 4.2, ...t },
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
/** The CUDA worker's Turbo row (health); Cohere comes from the worker's own `/api/workers` rows (`coRow`). */
const cudaModels = (t: Partial<WorkerModel> = {}): WorkerModel[] => [
  { key: "turbo", model_id: "large-v3-turbo", name: "whisper-large-v3-turbo", size_bytes: 1.621e9, installed: true, loaded: false, download: null, live_delay_sec: 4.2, ...t },
];
const coRow = (present: boolean, o: Partial<NonNullable<WorkerInfo["models"]>[number]> = {}) =>
  ({ id: "cohere-transcribe-2", name: "cohere-transcribe-2", present, loaded: false, size_bytes: 2.3e9, default: false, downloadable: true, ...o });
const CO_DL = { status: "running" as const, bytes: 0.943e9, total: 2.3e9, error: null, model_id: "cohere-transcribe-2" };
const cudaHealth = (w: Partial<Health["worker"]> = {}, extra: Partial<Health> = {}) =>
  health({ lmstudio: false, models_dir: "/models", models: cudaModels(), ...w }, extra);

describe("models state", () => {
  it("derives Turbo, also from a pre-P3.7 health; no Large-v3 row", () => {
    expect(workerModels(health()).map((m) => [m.key, m.installed])).toEqual([["turbo", true]]);
    const legacy = workerModels(health({ models: undefined, model_present: true }));
    expect(legacy.map((m) => [m.key, m.installed])).toEqual([["turbo", true]]);
  });
  it("another model's download doesn't make the app look like its model is downloading", () => {
    const h = health({ download: { status: "running", bytes: 1, total: 3, error: null, model_id: "cohere-transcribe-2" } });
    expect(modelState(h).kind).toBe("ok");
    expect(healthView(h, null).label).toBe("Healthy");
  });
});

describe("System → Models", () => {
  it("Mac: one Turbo row and Turbo-only radios; a missing Turbo downloads into the This Mac worker", async () => {
    act(() => setStateForTests({ host: hostInfo({ platform: "darwin", os: "macOS", gpu: null }), workers: [wk()], health: health(), settings: settings() }));
    const { unmount } = render(<ModelsSection />);
    expect(screen.getByText("~/.lmstudio/models/mlx-community/")).toBeInTheDocument();
    expect(screen.getByText(/live ~4 s behind \(measured\)/)).toBeInTheDocument();
    expect([...document.querySelectorAll(".mlist > .mrow code")].map((c) => c.textContent)).toEqual(["whisper-large-v3-turbo"]);
    expect(within(screen.getByRole("group", { name: "Final transcripts:" })).getAllByRole("radio").map((r) => r.closest("label")!.textContent)).toEqual(["Turbo"]);
    expect(within(screen.getByRole("group", { name: "Live:" })).getAllByRole("radio")).toHaveLength(1);
    expect(screen.queryByText(/Large-v3/)).toBeNull();
    unmount();
    act(() => setStateForTests({ health: health({ models: models({ installed: false, live_delay_sec: null }) }) }));
    const dl = vi.spyOn(api, "downloadModel").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(health());
    render(<ModelsSection />);
    expect(screen.getAllByText("download Turbo first")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: /^Download$/ }));
    await waitFor(() => expect(dl).toHaveBeenCalledWith("wk_mac", TURBO));
  });
  it("download progress with Cancel; App models folder without LM Studio", async () => {
    act(() => setStateForTests({ workers: [wk()], health: health({ lmstudio: false, models_dir: null, models: models({ installed: false, download: { status: "running", bytes: 0.656e9, total: 1.6e9, error: null } }) }), settings: settings() }));
    const cancel = vi.spyOn(api, "cancelDownload").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(health());
    render(<ModelsSection />);
    expect(screen.getByText(/App models folder:/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Turbo download" })).toHaveAttribute("aria-valuenow", "41");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith("wk_mac"));
  });
  it("Linux: lists Turbo and Cohere, the worker cache path, and downloads Cohere through the CUDA worker", async () => {
    act(() => setStateForTests({ host: hostInfo(), workers: [cuda({ models: [coRow(false)] })], settings: settings(), health: cudaHealth() }));
    const dl = vi.spyOn(api, "downloadModel").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    render(<ModelsSection />);
    expect(screen.getByText("Models")).toBeInTheDocument();
    expect(screen.getByText("worker/cuda/models")).toBeInTheDocument();
    expect(screen.getByText("/models")).toBeInTheDocument();
    expect([...document.querySelectorAll(".mlist > .mrow code")].map((c) => c.textContent)).toEqual(["whisper-large-v3-turbo", "cohere-transcribe-2"]);
    expect(screen.getByText("1.6 GB")).toBeInTheDocument();
    expect(screen.getByText("2.3 GB")).toBeInTheDocument();
    expect(screen.getByText("Live · Final")).toBeInTheDocument();
    expect(screen.getByText("not downloaded")).toBeInTheDocument();
    expect(screen.getByText(/Only one model stays in VRAM/)).toBeInTheDocument();
    expect(screen.queryByText(/App models folder:|Saved to/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Download$/ }));
    await waitFor(() => expect(dl).toHaveBeenCalledWith("wk_cuda", "cohere-transcribe-2"));
  });
  it("Linux: download progress with Cancel, and a failure that offers Retry", async () => {
    act(() => setStateForTests({ host: hostInfo(), workers: [cuda({ models: [coRow(false)] })], settings: settings(), health: cudaHealth({ download: CO_DL }) }));
    const cancel = vi.spyOn(api, "cancelDownload").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    const { unmount } = render(<ModelsSection />);
    expect(screen.getByRole("progressbar", { name: "Cohere Transcribe 2 download" })).toHaveAttribute("aria-valuenow", "41");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith("wk_cuda"));
    unmount();
    act(() => setStateForTests({ health: cudaHealth({ download: { ...CO_DL, status: "failed", error: "connection reset" } }) }));
    render(<ModelsSection />);
    expect(screen.getByText("Download failed: connection reset")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Retry download/ })).toBeInTheDocument();
  });
  it("Linux: the in-VRAM chip follows the worker, and only a real VRAM error gets the amber block", () => {
    act(() => setStateForTests({ host: hostInfo(), workers: [cuda({ models: [coRow(true, { loaded: true })] })], settings: settings(), health: cudaHealth() }));
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    const { unmount } = render(<ModelsSection />);
    expect(screen.getByText("in VRAM")).toBeInTheDocument();
    unmount();
    act(() => setStateForTests({
      workers: [cuda({ models: [coRow(false)] })],
      health: cudaHealth({ download: { ...CO_DL, status: "failed", bytes: 0, error: "not enough VRAM: 4200 MB needed, 3050 MB free" } }),
    }));
    render(<ModelsSection />);
    expect(screen.getByText(/Not enough VRAM to load Cohere Transcribe 2\./)).toBeInTheDocument();
    expect(screen.getByText(/not enough VRAM: 4200 MB needed/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.queryByText(/Download failed:/)).not.toBeInTheDocument();
  });
});

describe("Transcribe: Model select and Live model", () => {
  it("Mac: Default · Turbo and Turbo only (no Large-v3)", () => {
    act(() => setStateForTests({ workers: [wk()], health: health(), settings: settings() }));
    render(<ModelSelect value="" onChange={() => {}} />);
    const sel = screen.getByRole("combobox", { name: "Model" });
    expect(within(sel).getAllByRole("option").map((o) => o.textContent)).toEqual(["Default · Turbo", "Turbo (fast)"]);
  });
  it("Linux: the Model select shows for a worker that manages models (CUDA), with the worker's own state", () => {
    act(() => setStateForTests({ host: hostInfo(), workers: [cuda()], health: cudaHealth(), settings: settings() }));
    render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
    fireEvent.click(screen.getByRole("button", { name: /^Options/ })); // 52d: settings are behind Options
    const model = screen.getByRole("combobox", { name: "Model" });
    expect(within(model).getByRole("option", { name: "Default · Turbo" })).toBeInTheDocument();
    expect(within(model).getByRole("option", { name: "Turbo (fast)" })).not.toBeDisabled();
    expect(within(model).queryByRole("option", { name: /Large-v3/ })).toBeNull();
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
  it("Live hint: measured delays, else the words before any measurement", () => {
    const withDelay = (turbo: number | null) => workerModels(cudaHealth({ models: cudaModels({ live_delay_sec: turbo }) }));
    expect(liveModelHint(withDelay(4.2))).toBe("Turbo ~4 s behind (measured)");
    expect(liveModelHint(withDelay(null))).toBe("Turbo: shortest delay");
  });
  it("Live model row on a Mac: Turbo only, pressed", () => {
    localStorage.setItem("liveOn", "on");
    act(() => setStateForTests({ health: health(), settings: settings() }));
    render(<RecorderProvider confirmFn={() => true}><LiveModelSeg /></RecorderProvider>);
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Turbo"]);
    expect(screen.getByRole("button", { name: "Turbo" })).toHaveAttribute("aria-pressed", "true");
  });
  it("the live session sends the chosen model", async () => {
    const fetchFn = vi.fn(async () => new Response(JSON.stringify({ session_id: "s1" }), { status: 201 })) as unknown as typeof fetch;
    const s = new LiveSession({ channels: 1, language: "auto", prompt: "", workerId: null, model: "cohere" }, () => 0, fetchFn);
    await s.start();
    expect(JSON.parse((fetchFn as any).mock.calls[0][1].body)).toMatchObject({ model: "cohere" });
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
  it("model-missing banner offers Turbo only (Large-v3 retired)", async () => {
    act(() => setStateForTests({ workers: [wk({ status: "model_missing" })], health: health({ model_present: false, models: models({ installed: false }) }) }));
    const dl = vi.spyOn(api, "downloadModel").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(health());
    render(<ModelBanner />);
    expect(screen.getByText("whisper-large-v3-turbo")).toBeInTheDocument();
    expect(screen.queryByText(/Large-v3/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Download Large-v3" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Download Turbo" }));
    await waitFor(() => expect(dl.mock.calls[0]?.[0]).toBe("wk_mac"));
  });
  it("the CUDA worker never shows a missing-model banner (Models has its Download rows)", () => {
    act(() => setStateForTests({ host: hostInfo(), workers: [cuda({ models: [coRow(false)] })], health: cudaHealth(), settings: settings({ final_model: "cohere" }) }));
    const { container } = render(<ModelBanner />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("31a–31d review fixes", () => {
  /** What /api/workers really returns on Linux: the builtin "This Mac" row is still there, switched off. */
  const mac = (o: Partial<WorkerInfo> = {}) => wk({ is_default: false, enabled: false, status: "offline", ...o });

  it("downloads through the enabled worker when the disabled builtin row comes first", async () => {
    expect(modelWorker([mac(), cuda()])?.id).toBe("wk_cuda");
    expect(modelWorker([mac({ is_default: true }), cuda({ is_default: false })])?.id).toBe("wk_cuda");
    act(() => setStateForTests({
      host: hostInfo(), workers: [mac(), cuda({ models: [coRow(false)] })], settings: settings(),
      health: cudaHealth(),
    }));
    const dl = vi.spyOn(api, "downloadModel").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    render(<ModelsSection />);
    fireEvent.click(screen.getByRole("button", { name: /^Download$/ }));
    await waitFor(() => expect(dl).toHaveBeenCalledWith("wk_cuda", "cohere-transcribe-2"));
  });

  it("the Mac keeps the builtin native worker as the download target", () => {
    expect(modelWorker([wk(), cuda({ is_default: false })])?.id).toBe("wk_mac");
  });

  it("Linux with a plain OpenAI-compatible default: no CUDA banner, no Download button", () => {
    const plain = cuda({ id: "wk_oai", name: "OpenAI server", models_capable: false, models: null });
    act(() => setStateForTests({
      host: hostInfo(), workers: [mac(), plain], routing: { fallback: "next_ready" },
      // a plain server lists no models: only its own model, and that one is present
      health: health({ model_present: true, models: undefined }), settings: settings(),
    }));
    const { container } = render(<ModelBanner />);
    expect(container).toBeEmptyDOMElement();
    expect(screen.queryByText(/isn't downloaded on this machine/)).not.toBeInTheDocument();
    render(<WorkersCard />);
    expect(screen.queryByRole("button", { name: /Download/ })).not.toBeInTheDocument();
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
    ({ model: "cohere", status: "done", progress: 1, eta_sec: null, processing_sec: 130, speed_x: 12, error: null,
      segments: [{ idx: 0, start: 0, end: 3, text: "Send it to Omar." }, { idx: 1, start: 3, end: 6, text: "طيب خلينا نبدأ بالأسعار." }], ...o });

  const withCohere = { workers: [cuda({ models: [coRow(true)] })], health: cudaHealth(), settings: settings() };
  it("side by side with summary, Only differences, RTL, and Use Cohere Transcribe 2", async () => {
    act(() => setStateForTests({ details: { j1: job() }, ...withCohere }));
    vi.spyOn(api, "variants").mockResolvedValue({ variants: [variant()] });
    const use = vi.spyOn(api, "useVariant").mockResolvedValue(job({ model: "cohere" }));
    vi.spyOn(api, "job").mockResolvedValue(job({ model: "cohere" }));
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
    fireEvent.click(screen.getByRole("button", { name: "Use Cohere Transcribe 2 transcript" }));
    await waitFor(() => expect(use).toHaveBeenCalledWith("j1", "cohere"));
  });
  it("progress while the comparison runs, and Keep discards the variant", async () => {
    act(() => setStateForTests({ details: { j1: job() }, ...withCohere }));
    const list = vi.spyOn(api, "variants").mockResolvedValue({ variants: [variant({ status: "running", progress: 0.41, segments: undefined, eta_sec: 80 })] });
    render(<ComparePanel jobId="j1" />);
    expect(await screen.findByText(/Transcribing with Cohere Transcribe 2/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "41");
    list.mockResolvedValue({ variants: [] });
    const del = vi.spyOn(api, "discardVariant").mockResolvedValue(undefined);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(del).toHaveBeenCalledWith("j1", "cohere"));
    expect(await screen.findByRole("button", { name: "Run Cohere Transcribe 2" })).toBeInTheDocument();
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

  it("on the CUDA worker (openai_compatible + models_capable) it offers Cohere and runs it", async () => {
    act(() => setStateForTests({ workers: [cuda({ models: [coRow(true)] })], health: cudaHealth(), settings: settings() }));
    const startSpy = vi.spyOn(api, "startVariant").mockResolvedValue({ model: "cohere", status: "queued", progress: 0, segments: null, error: null } as never);
    panel(doneJob({ worker_id: "wk_cuda" }));
    const run = await screen.findByRole("button", { name: /Run Cohere Transcribe 2/ });
    fireEvent.click(run);
    await waitFor(() => expect(startSpy).toHaveBeenCalledWith("j1", "cohere"));
  });

  it("run=1 starts exactly one comparison and is stripped, so a remount starts no second (52)", async () => {
    act(() => setStateForTests({ workers: [cuda({ models: [coRow(true)] })], health: cudaHealth(), settings: settings(), details: { j1: doneJob({ worker_id: "wk_cuda" }) } }));
    const startSpy = vi.spyOn(api, "startVariant").mockResolvedValue({ model: "cohere", status: "queued", progress: 0, segments: null, error: null } as never);
    const listSpy = vi.spyOn(api, "variants").mockResolvedValue({ variants: [] });
    window.history.replaceState(null, "", "#/job/j1?tab=compare&run=1");

    const first = render(<ComparePanel jobId="j1" />);
    await waitFor(() => expect(startSpy).toHaveBeenCalledTimes(1));
    expect(startSpy).toHaveBeenCalledWith("j1", "cohere");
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

  it("points at System → Models when Cohere isn't installed, and says why with no audio", async () => {
    act(() => setStateForTests({ workers: [cuda({ models: [coRow(false)] })], health: cudaHealth(), settings: settings() }));
    const r = panel(doneJob({ worker_id: "wk_cuda" }));
    expect(await screen.findByRole("link", { name: "Open System → Models" })).toHaveAttribute("href", "#/system?tab=models");
    r.unmount();
    act(() => setStateForTests({ workers: [cuda({ models: [coRow(true)] })] }));
    panel(doneJob({ worker_id: "wk_cuda", audio_available: false }));
    expect(await screen.findByText(/audio for this recording was deleted/)).toBeInTheDocument();
  });

  it("a worker with no second model (a Mac: Turbo only) says so and offers no Run", async () => {
    vi.spyOn(api, "variants").mockResolvedValue({ variants: [] });
    act(() => setStateForTests({ workers: [wk()], health: health(), settings: settings() }));
    panel(doneJob({ worker_id: "wk_mac" }));
    expect(await screen.findByText("This worker has no other model to compare with.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Run / })).toBeNull();
  });
});

/**
 * 26 Oct 2026: the live app said "model idle" with no way to release or delete a model. Each row now offers
 * Unload (resident) or Remove from disk (installed), using the worker's own `disk_mb` / `can_remove` /
 * `remove_reason` (#48) — never an estimate, and never on the Mac (LM Studio owns those files).
 */
describe("26 Oct: Unload and Remove from disk on the model rows", () => {
  /** Turbo resident (health) and Cohere installed (the worker's own row), with #48's remove keys. */
  const installedRows = (): WorkerModel[] => [
    { key: "turbo", model_id: "large-v3-turbo", name: "whisper-large-v3-turbo", size_bytes: 1.621e9, installed: true, loaded: true,
      download: null, live_delay_sec: 4.2, disk_mb: 1546, can_remove: false, remove_reason: "In use — it unloads after 5 minutes idle." },
  ];
  const co = (o: Parameters<typeof coRow>[1] = {}) => coRow(true, { size_bytes: 3.09e9, disk_mb: 2948, can_remove: true, remove_reason: null, ...o });
  const linux = (models: WorkerModel[], extra: Partial<Health["worker"]> = {}, cohere = co()) =>
    act(() => setStateForTests({
      host: hostInfo(), workers: [cuda({ models: cohere ? [cohere] : [] })], settings: settings({ final_model: "turbo", live_model: "turbo" }),
      health: cudaHealth({ models, ...extra }),
    }));

  it("resident row shows Unload, installed row shows Remove from disk, and neither shows the other", () => {
    linux(installedRows());
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    render(<ModelsSection />);
    expect(screen.getByRole("button", { name: "Unload Turbo" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove from disk — Cohere Transcribe 2" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove from disk — Turbo" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Unload Cohere Transcribe 2" })).toBeNull();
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
    const remove = vi.spyOn(api, "removeWorkerModel").mockResolvedValue({ ok: true, removed: "cohere-transcribe-2", freed_mb: 2948, freed_bytes: 3.09e9 });
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth({ models: installedRows() }));
    vi.spyOn(api, "workers").mockResolvedValue({ workers: [cuda({ models: [co({ present: false, can_remove: false })] })], routing: { fallback: "next_ready" } });
    render(<ModelsSection />);
    fireEvent.click(screen.getByRole("button", { name: "Remove from disk — Cohere Transcribe 2" }));
    const dialog = screen.getByRole("alertdialog", { name: "Remove cohere-transcribe-2 from disk?" });
    expect(dialog).toHaveTextContent("Frees 3.1 GB. Recordings and transcripts are not touched.");
    expect(remove).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("wk_cuda", "cohere-transcribe-2"));
    expect(await screen.findByText("Removed — 3.1 GB freed.")).toBeInTheDocument();
    // The row flips to not downloaded, with the Download button back.
    expect(await screen.findByText("not downloaded")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Download$/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove from disk — Cohere Transcribe 2" })).toBeNull();
  });

  it("Cancel (or Escape) closes the confirm and deletes nothing", () => {
    linux(installedRows());
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    const remove = vi.spyOn(api, "removeWorkerModel").mockResolvedValue({});
    render(<ModelsSection />);
    fireEvent.click(screen.getByRole("button", { name: "Remove from disk — Cohere Transcribe 2" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    // Keyboard: Escape closes it too, and still nothing is sent.
    fireEvent.click(screen.getByRole("button", { name: "Remove from disk — Cohere Transcribe 2" }));
    fireEvent.keyDown(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Cancel" }), { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(remove).not.toHaveBeenCalled();
  });

  it("a row the worker says cannot be removed is disabled and shows the worker's own reason", () => {
    linux(installedRows(), {}, co({ can_remove: false, remove_reason: "The GPU is transcribing — models can't be removed until the job finishes." }));
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth());
    render(<ModelsSection />);
    expect(screen.getByRole("button", { name: "Remove from disk — Cohere Transcribe 2" })).toBeDisabled();
    expect(screen.getByText("The GPU is transcribing — models can't be removed until the job finishes.")).toBeInTheDocument();
  });

  it("a 409 shows the worker's sentence in the row, and nothing was removed", async () => {
    linux(installedRows());
    vi.spyOn(api, "removeWorkerModel").mockRejectedValue(new ApiError(409, "In use — it unloads after 5 minutes idle."));
    vi.spyOn(api, "health").mockResolvedValue(cudaHealth({ models: installedRows() }));
    render(<ModelsSection />);
    fireEvent.click(screen.getByRole("button", { name: "Remove from disk — Cohere Transcribe 2" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Remove" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("In use — it unloads after 5 minutes idle.");
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Remove from disk — Cohere Transcribe 2" })).toBeInTheDocument();
  });

  it("while a row downloads there is only Cancel — no Unload, no Remove", () => {
    linux([
      { ...installedRows()[0], loaded: false, can_remove: false, download: { status: "running", bytes: 1, total: 2, error: null, model_id: "large-v3-turbo" } },
    ], {}, coRow(false));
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
      health: health({ models: models({ loaded: true }) }),
    }));
    vi.spyOn(api, "health").mockResolvedValue(health({ models: models({ loaded: true }) }));
    render(<ModelsSection />);
    expect(screen.queryByRole("button", { name: /^Unload / })).toBeNull();
    expect(screen.queryByRole("button", { name: /Remove .* from disk/ })).toBeNull();
    expect(screen.getByText("Managed by LM Studio · cloud models are set on their worker row.")).toBeInTheDocument(); // #71-5 one footnote line
  });
});

describe("#69 live updates: Models", () => {
  it("a models change (downloaded on another device) re-reads health + workers and the row turns installed", async () => {
    act(() => setStateForTests({ host: hostInfo({ platform: "darwin", os: "macOS", gpu: null }), workers: [wk()], health: health({ models: models({ installed: false }) }), settings: settings() }));
    const h = vi.spyOn(api, "health").mockResolvedValue(health());
    const w = vi.spyOn(api, "workers").mockResolvedValue({ workers: [wk()], routing: { fallback: "next_ready" } });
    render(<ModelsSection />);
    expect(within(screen.getByRole("group", { name: "Final transcripts:" })).getByRole("radio", { name: "Turbo" })).toBeDisabled();
    emitChange("models");
    await waitFor(() => expect(within(screen.getByRole("group", { name: "Final transcripts:" })).getByRole("radio", { name: "Turbo" })).not.toBeDisabled());
    expect(h).toHaveBeenCalled();
    expect(w).toHaveBeenCalled();
  });
});

describe("#93: Cohere Transcribe 2", () => {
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
    expect(fin.getByRole("note")).toHaveTextContent("Dictation and the API use Turbo; clips under 4 s use Turbo, translations use the text model (System → Text & documents); Auto language needs Turbo downloaded, or jobs are refused.");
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
  it("Final = Cohere: the names field is off only where the worker lists Cohere (elsewhere Turbo runs)", () => {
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
