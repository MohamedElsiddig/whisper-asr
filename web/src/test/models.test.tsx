import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Health, HostInfo, JobDetail, Settings, Variant, WorkerInfo, WorkerModel } from "../api/types";
import { LiveModelSeg, ModelSelect, ModelsSection, SetupBanner } from "../components/Models";
import { ModelBanner, WorkersCard } from "../components/Workers";
import { healthView } from "../lib/health";
import { modelState } from "../lib/modelState";
import { workerModels } from "../lib/models";
import { alignRows, summarize, wordDiff } from "../lib/compare";
import { ComparePage } from "../pages/Compare";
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
  it("Linux: models come from the CUDA worker — no MLX rows, downloads or progress, just a note", () => {
    act(() => setStateForTests({
      host: hostInfo(), workers: [wk()], settings: settings(),
      health: health({ lmstudio: false, models_dir: null, models: models({ download: { status: "running", bytes: 1.271e9, total: 3.1e9, error: null } }) }),
    }));
    render(<ModelsSection />);
    expect(screen.getByText("Models")).toBeInTheDocument();
    expect(screen.getByText(/provided by the CUDA worker/)).toBeInTheDocument();
    expect(screen.getByText("worker/cuda/models")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Download/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Final transcripts:" })).not.toBeInTheDocument();
    expect(screen.queryByText(/App models folder:|Saved to/)).not.toBeInTheDocument();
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
  it("Linux: no Model select — the CUDA worker owns the model, the Worker select picks the machine", () => {
    act(() => setStateForTests({
      host: hostInfo(),
      workers: [wk(), wk({ id: "wk_cuda", name: "4070 CUDA", kind: "openai_compatible", builtin: false, is_default: true, has_token: false })],
      health: health(), settings: settings(),
    }));
    render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
    expect(screen.queryByRole("combobox", { name: "Model" })).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Worker" })).toHaveDisplayValue("Default · 4070 CUDA");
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
    expect(screen.getByText("not set up")).toBeInTheDocument();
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
    render(<ComparePage jobId="j1" />);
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
    render(<ComparePage jobId="j1" />);
    expect(await screen.findByText(/Transcribing with Large-v3/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "41");
    list.mockResolvedValue({ variants: [] });
    const del = vi.spyOn(api, "discardVariant").mockResolvedValue(undefined);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(del).toHaveBeenCalledWith("j1", "large-v3"));
    expect(await screen.findByRole("button", { name: "Run Large-v3" })).toBeInTheDocument();
  });
});
