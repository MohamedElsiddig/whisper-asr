import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Health, WorkerInfo } from "../api/types";
import { ModelBanner, validateWorker, WorkersCard, WorkerSelect } from "../components/Workers";
import { healthView } from "../lib/health";
import { modelState } from "../lib/modelState";

afterEach(() => vi.restoreAllMocks());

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
    fireEvent.click(screen.getByRole("button", { name: /Download to LM Studio folder/ }));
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
    expect(screen.getByRole("button", { name: /Download again/ })).toBeInTheDocument();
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
    act(() => setStateForTests({ workers: list, routing: { fallback: "next_ready" }, health: health({ model_present: true }) }));
    const route = vi.spyOn(api, "setRouting").mockResolvedValue({ fallback: "wait" });
    render(<WorkersCard />);
    expect(screen.getAllByRole("button", { name: "Remove" })).toHaveLength(2);
    expect(screen.getByText("offline")).toBeInTheDocument();
    expect(screen.getByText("no auth")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "use the next ready worker" })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: "wait" }));
    await waitFor(() => expect(route).toHaveBeenCalledWith({ fallback: "wait" }));
  });
  it("tests an unsaved worker and fills the model from the result", async () => {
    act(() => setStateForTests({ workers: list, routing: { fallback: "next_ready" } }));
    const t = vi.spyOn(api, "testWorkerDraft").mockResolvedValue({ ok: true, latency_ms: 38, models: ["large-v3-turbo", "large-v3"] });
    const add = vi.spyOn(api, "addWorker").mockResolvedValue(wk({ id: "wk_new", name: "Studio PC", builtin: false, is_default: false }));
    vi.spyOn(api, "workers").mockResolvedValue({ workers: list, routing: { fallback: "next_ready" } });
    render(<WorkersCard />);
    fireEvent.click(screen.getByRole("button", { name: "Add worker" }));
    expect(screen.getByRole("button", { name: "Add worker" })).toHaveClass("addbtn");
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
    fireEvent.click(within(secondRow).getByRole("button", { name: /Download to LM Studio folder/ }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("wk_2", "mlx-community/whisper-tiny-mlx"));
  });
});
