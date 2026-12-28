import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { emitChange } from "./changeFeed";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { applyJobEvent, getState, setStateForTests, stopResidencyPoll } from "../api/store";
import type { Health, HostInfo, WorkerInfo } from "../api/types";
import type { BuiltinState } from "../lib/vram";
import { ModelBanner, WorkersCard, WorkerSelect } from "../components/Workers";
import { validateWorker } from "../components/WorkerForm";
import { TopBar } from "../components/Shell";
import { Kpis } from "../components/Kpis";
import { SystemPage } from "../pages/System";
import { healthView, memoryView } from "../lib/health";
import { modelState } from "../lib/modelState";

afterEach(() => {
  vi.restoreAllMocks();
  act(() => setStateForTests({ host: null, hostStatus: "absent", builtinText: null }));
});

/** A Linux laptop: the builtin MLX worker does not exist there. */
const linuxHost = { platform: "linux", os: "Linux", chip: "AMD Ryzen 9", memory_bytes: 32e9,
  helper: { online: true, last_seen: null }, lmstudio: { found: false, path: null }, models: [], existing_env: null,
  gpu: { vendor: "nvidia", name: "NVIDIA GeForce RTX 4070", docker_gpu: true }, mode: "app-only",
  worker: { state: "not_set_up", detail: "app-only mode", worker_id: null }, action: null } as unknown as HostInfo;

const wk = (o: Partial<WorkerInfo>): WorkerInfo => ({
  id: "wk_mac", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: "••••3e9a", model: null,
  is_default: true, enabled: true, builtin: true, status: "ready", device: "Apple M5 Max", model_line: "Apple M5 Max · large-v3-turbo · MLX fp16",
  latency_ms: 12, last_seen_at: null, ...o,
});
const health = (w: Partial<Health["worker"]>, extra: Partial<Health> = {}): Health =>
  ({ status: "healthy", error: null, worker: { model_loaded: false, model_path: "/m", model_id: "mlx-community/whisper-large-v3-turbo", ...w }, ...extra }) as unknown as Health;

describe("model state", () => {
  it("detects missing and downloading", () => {
    expect(modelState(health({ model_present: true })).kind).toBe("ok");
    expect(modelState(health({ model_present: false })).kind).toBe("missing");
    const d = modelState(health({ model_present: false, download: { status: "running", bytes: 41, total: 100, error: null } }));
    expect(d).toMatchObject({ kind: "downloading", pct: 41 });
    expect(healthView(health({ model_present: false }), null).label).toBe("Model missing");
    expect(healthView(health({ model_present: false, download: { status: "running", bytes: 41, total: 100, error: null } }), null)).toMatchObject({ label: "Downloading model · 41%", tile: "Downloading" });
  });
  it("offers the download in the banner and calls the API for the builtin worker", async () => {
    act(() => setStateForTests({ workers: [wk({ status: "model_missing" })], health: health({ model_present: false, suggested: { model_id: "mlx-community/whisper-large-v3-turbo", size_bytes: 1.6 * 1024 ** 3, reason: "Apple M5 Max, 36 GB unified" } }) }));
    const spy = vi.spyOn(api, "downloadModel").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(health({ model_present: false }));
    render(<ModelBanner />);
    expect(screen.getByText(/Apple M5 Max, 36 GB unified/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Download Turbo$/ }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("wk_mac", "mlx-community/whisper-large-v3-turbo"));
  });
});

describe("download cancel", () => {
  it("cancels a running download and offers Download again after", async () => {
    const running = health({ model_present: false, download: { status: "running", bytes: 41, total: 100, error: null } });
    act(() => setStateForTests({ workers: [wk({ status: "model_missing" })], health: running }));
    const cancel = vi.spyOn(api, "cancelDownload").mockResolvedValue({ status: "cancelled" });
    vi.spyOn(api, "health").mockResolvedValue(running);
    const { unmount } = render(<ModelBanner />);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith("wk_mac"));
    unmount();
    act(() => setStateForTests({ health: health({ model_present: false, download: { status: "cancelled", bytes: 41, total: 100, error: null } }) }));
    render(<ModelBanner />);
    expect(screen.getByText("Download cancelled")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Download Turbo again/ })).toBeInTheDocument();
  });
});

describe("workers", () => {
  const list = [wk({}), wk({ id: "wk_4070", name: "4070 laptop", kind: "openai_compatible", builtin: false, is_default: false, has_token: false }), wk({ id: "wk_imac", name: "Office iMac", builtin: false, is_default: false, status: "offline" })];
  it("select defaults to the default worker and disables offline ones", () => {
    act(() => setStateForTests({ workers: list }));
    const onChange = vi.fn();
    render(<WorkerSelect value="" onChange={onChange} />);
    const sel = screen.getByRole("combobox", { name: "Worker" });
    expect(sel).toHaveDisplayValue("Default · This Mac");
    expect(screen.getByRole("option", { name: "Office iMac (offline)" })).toBeDisabled();
    fireEvent.change(sel, { target: { value: "wk_4070" } });
    expect(onChange).toHaveBeenCalledWith("wk_4070");
  });
  it("lists rows, hides Remove for builtin, and sets routing", async () => {
    act(() => setStateForTests({ workers: list, routing: { fallback: "next_ready" }, health: health({ model_present: true, online: true }) }));
    const route = vi.spyOn(api, "setRouting").mockResolvedValue({ fallback: "wait" });
    render(<WorkersCard />);
    expect(screen.getAllByRole("button", { name: "Remove" })).toHaveLength(2);
    expect(screen.getByText("Offline")).toBeInTheDocument(); // #71-3 capitalised chip words
    expect(screen.getByText("No auth")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "use the next ready worker" })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: "wait" }));
    await waitFor(() => expect(route).toHaveBeenCalledWith({ fallback: "wait" }));
  });
  it("A76: the footer says the app is open on the network when it is published there", () => {
    act(() => setStateForTests({ workers: list, health: health({ model_present: true }), settings: { app_published: "network", access_password_set: false } as never }));
    const { unmount } = render(<WorkersCard />);
    expect(screen.getByText(/This app is open on the network with no password/)).toBeInTheDocument();
    expect(screen.queryByText(/stays on localhost/)).toBeNull();
    unmount();
    act(() => setStateForTests({ settings: { app_published: "local", access_password_set: false } as never }));
    render(<WorkersCard />);
    expect(screen.getByText(/The app stays on localhost/)).toBeInTheDocument();
  });
  it("hides the builtin This Mac row on Linux (no native MLX worker there)", () => {
    act(() => setStateForTests({ workers: list, routing: { fallback: "next_ready" }, health: health({ model_present: true }), host: linuxHost, hostStatus: "ok" }));
    render(<WorkersCard />);
    expect(screen.queryByText("This Mac")).not.toBeInTheDocument();
    expect(screen.getByText(/from this machine only/)).toBeInTheDocument();
    expect(screen.getByText("4070 laptop")).toBeInTheDocument();
  });
  it("WorkerSelect on Linux drops This Mac and defaults to the CUDA worker", () => {
    const linuxList = [wk({}), wk({ id: "wk_4070", name: "4070 laptop", kind: "openai_compatible", builtin: false, is_default: true, has_token: false })];
    act(() => setStateForTests({ workers: linuxList, host: linuxHost, hostStatus: "ok" }));
    render(<WorkerSelect value="" onChange={() => {}} />);
    const sel = screen.getByRole("combobox", { name: "Worker" });
    expect(sel).toHaveDisplayValue("Default · 4070 laptop");
    expect(screen.queryByRole("option", { name: /This Mac/ })).toBeNull();
  });
  it("tests an unsaved worker and fills the model from the result", async () => {
    act(() => setStateForTests({ workers: list, routing: { fallback: "next_ready" } }));
    const t = vi.spyOn(api, "testWorkerDraft").mockResolvedValue({ ok: true, latency_ms: 38, models: ["large-v3-turbo", "cohere-transcribe-2"] });
    const add = vi.spyOn(api, "addWorker").mockResolvedValue(wk({ id: "wk_new", name: "Studio PC", builtin: false, is_default: false }));
    vi.spyOn(api, "workers").mockResolvedValue({ workers: list, routing: { fallback: "next_ready" } });
    render(<WorkersCard />);
    fireEvent.click(screen.getByRole("button", { name: "Add worker" }));
    expect(screen.getByRole("button", { name: "Add worker" })).toHaveClass("addbtn");
    // #50 S2: Add worker opens the chooser; the shipped form is one click away, unchanged (50e).
    fireEvent.click(screen.getByRole("radio", { name: /I already run a worker/ }));
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Studio PC" } });
    fireEvent.change(screen.getByLabelText("URL"), { target: { value: "http://10.0.0.5:9000/v1" } });
    fireEvent.click(screen.getByRole("button", { name: "Test connection" }));
    expect(await screen.findByText("✓ reachable · 2 models · 38 ms")).toBeInTheDocument();
    expect(t).toHaveBeenCalledWith(expect.objectContaining({ kind: "openai_compatible", url: "http://10.0.0.5:9000/v1" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(add).toHaveBeenCalledWith(expect.objectContaining({ name: "Studio PC", model: "large-v3-turbo" })));
  });
  it("validates the form", () => {
    expect(validateWorker({ name: "", kind: "native", url: "http://x", token: "", model: "" })).toMatch(/name/);
    expect(validateWorker({ name: "a", kind: "native", url: "ftp://x", token: "", model: "" })).toMatch(/http/);
    expect(validateWorker({ name: "a", kind: "openai_compatible", url: "http://x:9000/v1", token: "", model: "" })).toMatch(/model/);
    expect(validateWorker({ name: "a", kind: "native", url: "http://127.0.0.1:9001", token: "", model: "" })).toBeNull();
  });
});

describe("KPI memory tile", () => {
  it("shows real VRAM from the CUDA worker, with a used/total bar", () => {
    act(() =>
      setStateForTests({
        host: linuxHost,
        hostStatus: "ok",
        health: health({
          model_loaded: true,
          mem_kind: "vram",
          gpu_name: "NVIDIA GeForce RTX 4070 Laptop GPU",
          active_mem_bytes: 2 * 1024 ** 3,
          total_mem_bytes: 8 * 1024 ** 3,
        }),
      }),
    );
    render(<Kpis />);
    const tile = screen.getByText("GPU memory").closest(".kpi") as HTMLElement;
    expect(within(tile).getByText("2.0")).toBeInTheDocument();
    expect(within(tile).getByText("/ 8 GB VRAM")).toBeInTheDocument();
    const bar = within(tile).getByRole("img");
    expect(bar).toHaveClass("bar");
    expect(bar).toHaveAttribute("title", "NVIDIA GeForce RTX 4070 Laptop GPU");
    expect(bar).toHaveAttribute("aria-label", "2.0 of 8 GB VRAM on NVIDIA GeForce RTX 4070 Laptop GPU");
    expect(bar.querySelector("i")).toHaveStyle({ width: "25%" });
    expect(within(tile).queryByText(/unified/)).toBeNull();
    expect(within(tile).queryByText(/model unloaded/)).toBeNull();
  });

  it("keeps the unified label, bar and idle line on a Mac", () => {
    act(() =>
      setStateForTests({
        host: null,
        hostStatus: "absent",
        health: health({ mem_kind: "unified", model_loaded: true, active_mem_bytes: 2 * 1024 ** 3, total_mem_bytes: 36 * 1024 ** 3 }),
      }),
    );
    const { unmount } = render(<Kpis />);
    const tile = screen.getByText("Model memory").closest(".kpi") as HTMLElement;
    expect(within(tile).getByText("2.0")).toBeInTheDocument();
    expect(within(tile).getByText("/ 36 GB unified")).toBeInTheDocument();
    expect(within(tile).getByRole("img")).toHaveAttribute("aria-label", "2.0 of 36 GB");
    expect(within(tile).queryByText("GPU memory")).toBeNull();
    unmount();
    // Same Mac, model unloaded: today's idle wording, no bar.
    act(() =>
      setStateForTests({ health: health({ mem_kind: "unified", model_loaded: false, active_mem_bytes: 0, total_mem_bytes: 36 * 1024 ** 3 }) }),
    );
    render(<Kpis />);
    expect(screen.getByText("model unloaded · idle")).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("shows — when the worker reports no memory at all", () => {
    act(() =>
      setStateForTests({
        host: linuxHost,
        hostStatus: "ok",
        health: health({ model_loaded: false, mem_kind: null, active_mem_bytes: 0, total_mem_bytes: 0 }),
      }),
    );
    render(<Kpis />);
    const tile = screen.getByText("Model memory").closest(".kpi") as HTMLElement;
    expect(within(tile).getByText("—")).toBeInTheDocument();
    expect(within(tile).getByText("/ — GB")).toBeInTheDocument();
    expect(within(tile).getByText("not reported")).toBeInTheDocument();
    expect(within(tile).queryByText(/unified/)).toBeNull();
  });

  it("treats an older Mac backend without mem_kind as unified, but never invents numbers", () => {
    expect(memoryView(health({ active_mem_bytes: 1, total_mem_bytes: 2 }).worker, "darwin")).toMatchObject({ kind: "unified", pct: 50 });
    expect(memoryView(health({ active_mem_bytes: 0, total_mem_bytes: 0 }).worker, "linux").kind).toBeNull();
    expect(memoryView(undefined, "linux")).toMatchObject({ kind: null, used: null, total: null, pct: 0 });
  });
});

describe("System worker card memory", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("shows VRAM, the bar and the gpu name on the CUDA worker", () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("[]", { status: 200, headers: { "Content-Type": "application/json" } })));
    act(() =>
      setStateForTests({
        host: linuxHost,
        hostStatus: "ok",
        providers: [],
        // #71-5: the details live under the default row (the local CUDA worker here)
        workers: [wk({ id: "gpu", name: "GPU worker (this machine)", kind: "openai_compatible", builtin: false, models_capable: true, device: "cuda", model_line: "cuda · large-v3-turbo" })],
        routing: { fallback: "next_ready" },
        settings: { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "ar", filler_filter: true },
        health: health(
          {
            model_loaded: true,
            mem_kind: "vram",
            gpu_name: "NVIDIA GeForce RTX 4070 Laptop GPU",
            active_mem_bytes: 2 * 1024 ** 3,
            peak_mem_bytes: 3 * 1024 ** 3,
            total_mem_bytes: 8 * 1024 ** 3,
          },
          { app: { uptime_sec: 600, version: "0.1.0" }, queue: { waiting: 0, running: 0 }, limits: { max_upload_mb: 2048 } },
        ),
      }),
    );
    render(<SystemPage />);
    fireEvent.click(screen.getByRole("tab", { name: /^Machines & models/ }));
    // #71 d + 71-5: the worker's details open inside the default row of the Workers section
    fireEvent.click(screen.getByRole("button", { name: /^Workers/ }));
    fireEvent.click(within(screen.getByRole("tabpanel")).getByRole("button", { name: /^Details/ }));
    const row = within(screen.getByRole("tabpanel")).getByText("GPU memory (VRAM)").nextElementSibling as HTMLElement;
    expect(row).toHaveTextContent("2.0 / 8 GB VRAM · peak 3.0 GB");
    expect(row).toHaveTextContent("reported by the worker container · NVIDIA GeForce RTX 4070 Laptop GPU");
    expect(within(row).getByRole("img")).toHaveAttribute("aria-label", "2.0 of 8 GB VRAM");
    expect(screen.queryByText("Model memory")).toBeNull();
  });
});

describe("loaded model in the header pill and the worker card", () => {
  afterEach(() => vi.unstubAllGlobals());
  /** A health payload with the app/queue/limits the System page reads. */
  const healthFull = (w: Partial<Health["worker"]>) =>
    health(w, { app: { uptime_sec: 600, version: "0.1.0" }, queue: { waiting: 0, running: 0 }, limits: { max_upload_mb: 2048 } });
  const stubApi = () =>
    vi.stubGlobal("fetch", vi.fn(async () => new Response("[]", { status: 200, headers: { "Content-Type": "application/json" } })));
  const renderSystem = () => {
    stubApi();
    act(() =>
      setStateForTests({
        providers: [],
        // #71-5: the default row carries the details (the CUDA worker on Linux, This Mac otherwise)
        workers: [getState().host?.platform === "linux"
          ? wk({ id: "gpu", name: "GPU worker (this machine)", kind: "openai_compatible", builtin: false, models_capable: true, device: "cuda" })
          : wk({})],
        routing: { fallback: "next_ready" },
        settings: { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "ar", filler_filter: true },
      }),
    );
    render(<SystemPage />);
    fireEvent.click(screen.getByRole("tab", { name: /^Machines & models/ }));
    fireEvent.click(screen.getByRole("button", { name: /^Workers/ }));
    fireEvent.click(within(screen.getByRole("tabpanel")).getByRole("button", { name: /^Details/ }));
  };
  /** The Worker card's "Model" row, scoped to the visible panel (the other panels stay mounted but hidden). */
  const modelRow = () => within(screen.getByRole("tabpanel")).getByText("Model").nextElementSibling as HTMLElement;

  it("Linux: the pill shows what is on the GPU, not the configured model", () => {
    act(() =>
      setStateForTests({
        host: linuxHost,
        hostStatus: "ok",
        health: healthFull({ loaded_model: "cohere-transcribe-2", model: "large-v3-turbo", model_loaded: true, online: true, device: "cuda", runtime: "cuda", dtype: "float16" }),
      }),
    );
    render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
    expect(screen.getByText("cohere-transcribe-2 · cuda")).toBeInTheDocument();
    expect(screen.queryByText(/large-v3-turbo/)).toBeNull();
  });

  it("Linux: the Worker card's Model row shows the loaded model", () => {
    act(() =>
      setStateForTests({
        host: linuxHost,
        hostStatus: "ok",
        health: healthFull({ loaded_model: "cohere-transcribe-2", model: "large-v3-turbo", model_loaded: true, online: true, device: "cuda", runtime: "cuda", dtype: "float16" }),
      }),
    );
    renderSystem();
    const row = modelRow();
    expect(row).toHaveTextContent("cohere-transcribe-2 · cuda · float16");
    expect(row).not.toHaveTextContent("large-v3-turbo");
    expect(within(row).queryByText("idle")).toBeNull();
  });

  it("falls back to the configured model when an older backend omits loaded_model (macOS line unchanged)", () => {
    act(() =>
      setStateForTests({
        health: healthFull({ model: "large-v3-turbo", model_loaded: true, device: "Apple M5 Max", runtime: "metal · mlx", dtype: "fp16" }),
      }),
    );
    render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
    expect(screen.getByText("large-v3-turbo · mlx · fp16")).toBeInTheDocument();
  });

  it("falls back to the configured model in the Worker card when loaded_model is absent", () => {
    act(() =>
      setStateForTests({
        host: null,
        hostStatus: "absent",
        health: healthFull({ model: "large-v3-turbo", model_loaded: false, device: "Apple M5 Max", runtime: "metal · mlx", dtype: "fp16" }),
      }),
    );
    renderSystem();
    const row = modelRow();
    expect(row).toHaveTextContent("large-v3-turbo · mlx · fp16");
    expect(within(row).queryByText("idle")).toBeNull();
  });

  it("Linux: says model idle in the pill and adds an idle note when nothing is loaded", () => {
    act(() =>
      setStateForTests({
        host: linuxHost,
        hostStatus: "ok",
        health: healthFull({ loaded_model: null, model: "large-v3-turbo", model_loaded: false, online: true, device: "cuda", runtime: "cuda", dtype: "float16" }),
      }),
    );
    render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
    expect(screen.getByText("model idle · cuda")).toBeInTheDocument();
  });

  it("Linux: the Worker card keeps the configured model and marks it idle", () => {
    act(() =>
      setStateForTests({
        host: linuxHost,
        hostStatus: "ok",
        health: healthFull({ loaded_model: null, model: "large-v3-turbo", model_loaded: false, online: true, device: "cuda", runtime: "cuda", dtype: "float16" }),
      }),
    );
    renderSystem();
    const row = modelRow();
    expect(row).toHaveTextContent("large-v3-turbo · cuda · float16");
    expect(within(row).getByText("idle")).toBeInTheDocument();
  });

  it("Mac idle keeps today's configured model · engine · dtype line", () => {
    act(() =>
      setStateForTests({
        health: healthFull({ loaded_model: null, model: "large-v3-turbo", model_loaded: false, device: "Apple M5 Max", runtime: "metal · mlx", dtype: "fp16" }),
      }),
    );
    render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
    expect(screen.getByText("large-v3-turbo · mlx · fp16")).toBeInTheDocument();
    expect(screen.queryByText(/model idle/)).toBeNull();
  });
});

describe("model missing on a non-builtin default worker (QA 2026-10-21)", () => {
  it("downloads to the default worker and shows the banner on its row, not on This Mac", async () => {
    const mac = wk({ is_default: false });
    const second = wk({ id: "wk_2", name: "Second Mac", builtin: false, is_default: true, status: "model_missing" });
    act(() => setStateForTests({ workers: [mac, second], routing: { fallback: "next_ready" }, jobs: [],
      health: health({ model_present: false, suggested: { model_id: "mlx-community/whisper-tiny-mlx", size_bytes: 74e6, reason: "test" } }) }));
    const spy = vi.spyOn(api, "downloadModel").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(health({ model_present: false }));
    render(<WorkersCard />);
    const rows = screen.getAllByRole("listitem");
    const macRow = rows.find((r) => r.textContent?.includes("This Mac"))!;
    const secondRow = rows.find((r) => r.textContent?.includes("Second Mac"))!;
    expect(macRow.textContent).not.toMatch(/Model not downloaded/);
    expect(secondRow.textContent).toMatch(/Model not downloaded/);
    fireEvent.click(within(secondRow).getByRole("button", { name: /^Download Turbo$/ }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("wk_2", "mlx-community/whisper-tiny-mlx"));
  });
});

/**
 * 26 Oct 2026: the pill said "model idle · cuda" while the built-in clean-up model held ~4 GB, and there was no
 * way to release it. The top bar now names whichever model is resident and offers one Unload next to it.
 */
describe("26 Oct: the resident model in the top bar, and Unload", () => {
  /** The CUDA worker: the only model-managing worker, so the only one with a per-model unload route. */
  const cuda = (o: Partial<WorkerInfo> = {}): WorkerInfo => ({
    id: "wk_cuda", name: "4070 CUDA", kind: "openai_compatible", url: "http://host.docker.internal:9000/v1", has_token: false,
    token_hint: null, model: null, is_default: true, enabled: true, builtin: false, status: "ready", device: "cuda",
    model_line: "cuda · large-v3-turbo", latency_ms: 8, last_seen_at: null, models_capable: true,
    models: [{ id: "large-v3-turbo", name: "whisper-large-v3-turbo", present: true, loaded: false, size_bytes: 1.621e9, default: true },
             { id: "cohere-transcribe-2", name: "cohere-transcribe-2", present: true, loaded: false, size_bytes: 2.3e9, default: false }],
    ...o,
  });
  /** `GET /api/textmodel` → `builtin`, in the card's normalised shape (only what the top bar reads matters). */
  const builtinText = (loaded: string | null): BuiltinState => ({
    available: true, band: "swap", reason: null, memKind: "vram", gpuName: "NVIDIA GeForce RTX 4070",
    totalMb: 8192, freeMb: 4000, needMb: 4608, whisperMb: null, whisperWorstMb: 1600, headroomMb: 400,
    runtime: null, nCtx: 16384, nCtxSaved: 16384, contextPending: false, contextOptions: [],
    nCtxMin: 8192, nCtxMax: 65536, nCtxStep: 256, maxFittingNCtx: null, migratedFrom: null,
    // #49: a worker with no custom-model support (this fixture is about the resident pill).
    custom: { supported: false, usedMb: 0, totalMb: 0, models: 0, maxModels: 0, maxFileMb: 0, freeDiskMb: null, supportedArchitectures: [], warning: null },
    models: [
      { key: "3b", id: "text-qwen2.5-3b-q4", label: "qwen2.5-3b-instruct", quant: "Q4_K_M", sizeBytes: 2 * 1024 ** 3,
        diskMb: 2048, peakMb: 3361, needMb: 4608, kvMb: 1152, kvMbPer1k: 72, minTotalMb: 6144,
        suggestMinTotalMb: 0, suggested: false, community: false, experimental: false, languages: null,
        thinkingDefault: false, requiresStrip: false, installed: true,
        download: { status: "idle", bytes: 0, total: null, error: null }, allowed: true, disabledReason: null,
        unverifiedOnCard: false, custom: false, group: null, repo: null, revision: null, licence: null,
        licenceName: null, licenceUrl: null, arch: null, contextLength: null, blockedReason: null,
        vramEstimated: false, vramUnknown: false },
    ],
    downloadSupported: true, downloadReason: null, model: "3b", modelMissing: false, loaded, evictedWhisper: false,
    unloadWhisper: true, unloadDefault: true, risk: false, error: null,
  });
  const top = (o: { loaded?: string | null; worker?: Partial<Health["worker"]>; text?: string | null } = {}) =>
    act(() => setStateForTests({
      host: linuxHost,
      hostStatus: "ok",
      workers: [cuda()],
      builtinText: o.text === undefined ? builtinText(o.loaded ?? null) : o.text === null ? null : builtinText(o.text),
      health: health({ online: true, device: "cuda", runtime: "cuda", dtype: "float16", model: "large-v3-turbo", loaded_model: o.loaded ?? null, model_loaded: !!o.loaded, ...o.worker }),
    }));
  const idle = (w: Partial<Health["worker"]> = {}) => health({ online: true, device: "cuda", model: "large-v3-turbo", loaded_model: null, model_loaded: false, ...w });

  afterEach(() => act(() => setStateForTests({ workers: null })));

  it("Whisper resident: the pill names it and Unload is offered for it", () => {
    top({ loaded: "cohere-transcribe-2" });
    render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
    expect(screen.getByText("cohere-transcribe-2 · cuda")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Unload cohere-transcribe-2" })).toBeInTheDocument();
  });

  it("only the clean-up model resident: the pill says so instead of model idle", () => {
    top({ text: "text-qwen2.5-3b-q4" });
    render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
    expect(screen.getByText("qwen2.5-3b-instruct · clean-up")).toBeInTheDocument();
    expect(screen.queryByText(/model idle/)).toBeNull();
    expect(screen.getByRole("button", { name: "Unload qwen2.5-3b-instruct" })).toBeInTheDocument();
  });

  it("neither resident: model idle, and no Unload to offer", () => {
    top();
    render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
    expect(screen.getByText("model idle · cuda")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Unload / })).toBeNull();
  });

  it("no clean-up block from the backend leaves the pill exactly as before", () => {
    top({ text: null });
    render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
    expect(screen.getByText("model idle · cuda")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Unload / })).toBeNull();
  });

  it("Unload on a Whisper pill calls that worker's per-model route and reports what was freed", async () => {
    top({ loaded: "cohere-transcribe-2" });
    const unload = vi.spyOn(api, "unloadWorkerModel").mockResolvedValue({ ok: true, unloaded: "cohere-transcribe-2", was_loaded: true, freed_mb: 3212 });
    vi.spyOn(api, "health").mockResolvedValue(idle());
    vi.spyOn(api, "textModel").mockResolvedValue({ builtin: { loaded: null } } as never);
    render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Unload cohere-transcribe-2" }));
    await waitFor(() => expect(unload).toHaveBeenCalledWith("wk_cuda", "cohere-transcribe-2"));
    expect(await screen.findByText("Unloaded — 3.1 GB freed.")).toBeInTheDocument();
  });

  it("Unload on a clean-up pill calls the text model's route and names the model", async () => {
    top({ text: "text-qwen2.5-3b-q4" });
    const unload = vi.spyOn(api, "textModelBuiltinUnload").mockResolvedValue({});
    vi.spyOn(api, "health").mockResolvedValue(idle());
    vi.spyOn(api, "textModel").mockResolvedValue({ builtin: { loaded: null } } as never);
    render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Unload qwen2.5-3b-instruct" }));
    await waitFor(() => expect(unload).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("Unloaded — qwen2.5-3b-instruct.")).toBeInTheDocument();
  });

  it("a refused unload is the backend's sentence, next to the pill", async () => {
    top({ loaded: "cohere-transcribe-2" });
    vi.spyOn(api, "unloadWorkerModel").mockRejectedValue(new Error("The GPU is transcribing right now; unload it when the job finishes"));
    vi.spyOn(api, "health").mockResolvedValue(idle());
    render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Unload cohere-transcribe-2" }));
    expect(await screen.findByText(/Couldn't unload: The GPU is transcribing right now/)).toBeInTheDocument();
  });

  it("Mac: the configured model is shown and no Unload is offered (LM Studio owns that worker)", () => {
    act(() => setStateForTests({
      host: null,
      hostStatus: "absent",
      workers: [wk({ is_default: true })],
      builtinText: builtinText("text-qwen2.5-3b-q4"),
      health: health({ model: "large-v3-turbo", model_loaded: false, loaded_model: null, device: "Apple M5 Max", runtime: "metal · mlx", dtype: "fp16" }),
    }));
    render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
    expect(screen.getByText("large-v3-turbo · mlx · fp16")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Unload / })).toBeNull();
  });

  /**
   * 26 Oct 2026 (owner: "why i have to refresh"): the pill used to change only when the 10 s SSE health tick
   * arrived (or never, on a backend without `/api/host`). Every action site now starts a residency beat, and a
   * job's own transition does too, so the pill follows the worker with no reload.
   */
  describe("live pill: no refresh", () => {
    afterEach(() => stopResidencyPoll());

    it("Unload on the clean-up pill turns the header idle at once, without a remount", async () => {
      top({ text: "text-qwen2.5-3b-q4" });
      vi.spyOn(api, "textModelBuiltinUnload").mockResolvedValue({});
      // The worker answered: nothing resident, and no clean-up model on the card any more.
      vi.spyOn(api, "health").mockResolvedValue(idle());
      vi.spyOn(api, "textModel").mockResolvedValue({ builtin: { loaded: null, models: [] } } as never);
      vi.spyOn(api, "workers").mockResolvedValue({ workers: [cuda()], routing: { fallback: "next_ready" } } as never);
      const view = render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
      expect(screen.getByText("qwen2.5-3b-instruct · clean-up")).toBeInTheDocument();

      fireEvent.click(screen.getByRole("button", { name: "Unload qwen2.5-3b-instruct" }));
      // Same mounted component: the pill moved because the store did.
      expect(await screen.findByText("model idle · cuda")).toBeInTheDocument();
      expect(screen.queryByText(/clean-up/)).toBeNull();
      expect(screen.queryByRole("button", { name: /^Unload / })).toBeNull();
      expect(view.container.querySelector("header.top")).not.toBeNull();
    });

    it("a transcription starting swaps clean-up → Whisper on the same mounted pill", async () => {
      top({ text: "text-qwen2.5-3b-q4" });
      expect(screen.queryByText("large-v3-turbo · cuda")).toBeNull();
      render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
      expect(screen.getByText("qwen2.5-3b-instruct · clean-up")).toBeInTheDocument();

      // The worker evicts the clean-up model and loads Whisper for the job.
      vi.spyOn(api, "health").mockResolvedValue(health({ online: true, device: "cuda", model: "large-v3-turbo", loaded_model: "large-v3-turbo", model_loaded: true }));
      vi.spyOn(api, "textModel").mockResolvedValue({ builtin: { loaded: null, models: [] } } as never);
      vi.spyOn(api, "workers").mockResolvedValue({ workers: [cuda()], routing: { fallback: "next_ready" } } as never);

      act(() => applyJobEvent({ id: "j1", status: "running", created_at: "2026-10-26T12:00:00Z" } as never));

      expect(await screen.findByText("large-v3-turbo · cuda")).toBeInTheDocument();
      expect(screen.queryByText(/clean-up/)).toBeNull();
      expect(screen.getByRole("button", { name: "Unload large-v3-turbo" })).toBeInTheDocument();
    });

    it("the worker's own idle unload reaches the pill as 'model idle'", async () => {
      top({ loaded: "cohere-transcribe-2" });
      render(<TopBar page="system" theme="light" onToggleTheme={() => {}} />);
      expect(screen.getByText("cohere-transcribe-2 · cuda")).toBeInTheDocument();

      vi.spyOn(api, "health").mockResolvedValue(idle());
      vi.spyOn(api, "textModel").mockResolvedValue({ builtin: { loaded: null, models: [] } } as never);
      vi.spyOn(api, "workers").mockResolvedValue({ workers: [cuda()], routing: { fallback: "next_ready" } } as never);
      act(() => applyJobEvent({ id: "j1", status: "done", created_at: "2026-10-26T12:00:00Z" } as never));

      expect(await screen.findByText("model idle · cuda")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /^Unload / })).toBeNull();
    });
  });
});

describe("#69 live updates: Workers", () => {
  const mac = wk({});
  const studio = wk({ id: "wk_studio", name: "Studio PC", builtin: false, is_default: false, url: "http://192.168.1.50:9001", device: null, model_line: null });
  const rowOf = (name: string) => screen.getByText(name).closest("li")!;

  it("a workers change re-reads the list: a worker added elsewhere shows up", async () => {
    act(() => setStateForTests({ workers: [mac], routing: { fallback: "next_ready" } }));
    const get = vi.spyOn(api, "workers").mockResolvedValue({ workers: [mac, studio], routing: { fallback: "next_ready" } });
    render(<WorkersCard />);
    expect(screen.queryByText("Studio PC")).toBeNull();
    emitChange("workers");
    expect(await screen.findByText("Studio PC")).toBeInTheDocument();
    expect(get).toHaveBeenCalled();
  });

  it("69a Edit form: keeps your edits, names the field, Reload shows theirs, Save sends only yours", async () => {
    act(() => setStateForTests({ workers: [mac, studio], routing: { fallback: "next_ready" } }));
    const upd = vi.spyOn(api, "updateWorker").mockImplementation(async (_id, b) => ({ ...studio, url: "http://192.168.1.51:9001", ...b }) as WorkerInfo);
    vi.spyOn(api, "workers").mockResolvedValue({ workers: [mac, studio], routing: { fallback: "next_ready" } });
    render(<WorkersCard />);
    fireEvent.click(within(rowOf("Studio PC")).getByRole("button", { name: "Edit" }));
    const form = screen.getByRole("form", { name: "Edit Studio PC" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Studio 2" } });
    act(() => setStateForTests({ workers: [mac, { ...studio, url: "http://192.168.1.51:9001" }] }));
    expect(await within(form).findByText(/URL has a new value\. Your edits are kept\./)).toBeInTheDocument();
    expect(within(form).getByLabelText("Name")).toHaveValue("Studio 2");
    expect(within(form).getByLabelText("URL")).toHaveValue("http://192.168.1.50:9001");
    // Save keeps yours and leaves theirs alone: only the name is sent.
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(upd).toHaveBeenCalledWith("wk_studio", { name: "Studio 2" }));
  });

  it("69a Edit form: Reload takes the new values; a clean form follows silently", async () => {
    act(() => setStateForTests({ workers: [mac, studio], routing: { fallback: "next_ready" } }));
    render(<WorkersCard />);
    fireEvent.click(within(rowOf("Studio PC")).getByRole("button", { name: "Edit" }));
    const form = screen.getByRole("form", { name: "Edit Studio PC" });
    act(() => setStateForTests({ workers: [mac, { ...studio, url: "http://192.168.1.52:9001" }] }));
    await waitFor(() => expect(within(form).getByLabelText("URL")).toHaveValue("http://192.168.1.52:9001"));
    expect(within(form).queryByText(/Changed elsewhere/)).toBeNull();
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Studio 2" } });
    act(() => setStateForTests({ workers: [mac, { ...studio, url: "http://192.168.1.53:9001" }] }));
    fireEvent.click(await within(form).findByRole("button", { name: /^Reload this worker/ }));
    await waitFor(() => expect(within(form).getByLabelText("URL")).toHaveValue("http://192.168.1.53:9001"));
    expect(within(form).getByLabelText("Name")).toHaveValue("Studio PC");
    expect(within(form).getByText("Reloaded · new values shown")).toBeInTheDocument();
  });

  it("69a Edit form: removed elsewhere — the row stays while the form is open, amber note, Save off, Close", async () => {
    act(() => setStateForTests({ workers: [mac, studio], routing: { fallback: "next_ready" } }));
    render(<WorkersCard />);
    fireEvent.click(within(rowOf("Studio PC")).getByRole("button", { name: "Edit" }));
    fireEvent.change(within(screen.getByRole("form", { name: "Edit Studio PC" })).getByLabelText("Name"), { target: { value: "Studio 2" } });
    act(() => setStateForTests({ workers: [mac] }));
    const form = screen.getByRole("form", { name: "Edit Studio PC" });
    expect(within(form).getByLabelText("Name")).toHaveValue("Studio 2"); // same form, your edit kept
    expect(within(form).getByText(/This worker was removed, so it can't be saved\./)).toBeInTheDocument();
    expect(within(form).getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.click(within(form).getByRole("button", { name: "Close the form" }));
    await waitFor(() => expect(screen.queryByText("Studio PC")).toBeNull());
  });
});

describe("#69 review W4", () => {
  it("removing a worker while its own Edit form is open closes the form (no false 'Removed elsewhere', no ghost row)", async () => {
    const mac = wk({});
    const studio = wk({ id: "wk_studio", name: "Studio PC", builtin: false, is_default: false, url: "http://192.168.1.50:9001" });
    act(() => setStateForTests({ workers: [mac, studio], routing: { fallback: "next_ready" } }));
    vi.spyOn(api, "removeWorker").mockResolvedValue(undefined as never);
    vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<WorkersCard />);
    const row = screen.getByText("Studio PC").closest("li")!;
    fireEvent.click(within(row).getByRole("button", { name: "Edit" }));
    fireEvent.change(within(screen.getByRole("form", { name: "Edit Studio PC" })).getByLabelText("Name"), { target: { value: "x" } });
    fireEvent.click(within(row).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(screen.queryByText("Studio PC")).toBeNull());
    expect(screen.queryByText(/Removed elsewhere/)).toBeNull();
    expect(screen.queryByRole("form", { name: "Edit Studio PC" })).toBeNull();
  });

  it("a ghost row (removed elsewhere, form open) has its actions disabled", async () => {
    const mac = wk({});
    const studio = wk({ id: "wk_studio", name: "Studio PC", builtin: false, is_default: false, url: "http://192.168.1.50:9001" });
    act(() => setStateForTests({ workers: [mac, studio], routing: { fallback: "next_ready" } }));
    render(<WorkersCard />);
    const row = screen.getByText("Studio PC").closest("li")!;
    fireEvent.click(within(row).getByRole("button", { name: "Edit" }));
    act(() => setStateForTests({ workers: [mac] }));
    const ghost = screen.getByText("Studio PC").closest("li")!;
    for (const name of ["Test", "Edit", "Remove"]) expect(within(ghost).getAllByRole("button", { name })[0]).toBeDisabled();
  });
});

describe("#69 review S7: WorkerForm", () => {
  it("switching an OpenAI-compatible worker to native sends no model", async () => {
    const mac = wk({});
    const oa = wk({ id: "wk_oa", name: "OA box", kind: "openai_compatible", builtin: false, is_default: false, url: "http://10.0.0.5:9000/v1", model: "large-v3-turbo" });
    act(() => setStateForTests({ workers: [mac, oa], routing: { fallback: "next_ready" } }));
    const upd = vi.spyOn(api, "updateWorker").mockImplementation(async (_id, b) => ({ ...oa, ...b }) as WorkerInfo);
    vi.spyOn(api, "workers").mockResolvedValue({ workers: [mac, oa], routing: { fallback: "next_ready" } });
    vi.spyOn(api, "workerModels").mockResolvedValue({ models: [] } as never);
    render(<WorkersCard />);
    fireEvent.click(within(screen.getByText("OA box").closest("li")!).getByRole("button", { name: "Edit" }));
    const form = screen.getByRole("form", { name: "Edit OA box" });
    fireEvent.click(within(form).getByRole("button", { name: "Native worker" }));
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(upd).toHaveBeenCalledWith("wk_oa", { kind: "native" }));
  });
});
