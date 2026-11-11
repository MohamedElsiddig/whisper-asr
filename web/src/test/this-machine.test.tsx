import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { emitChange } from "./changeFeed";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { HostAction, HostInfo, WorkerInfo } from "../api/types";
import { hostView, stepProgress, ThisMachineCard } from "../components/ThisMachine";

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

const host = (o: Partial<HostInfo> = {}, w: Partial<HostInfo["worker"]> = {}): HostInfo => ({
  helper: { online: true, last_seen: new Date().toISOString() },
  os: "macOS",
  chip: "Apple M5 Max",
  memory_bytes: 36 * 1024 ** 3,
  platform: "darwin",
  lmstudio: { found: true, path: "/Users/you/.lmstudio/models" },
  models: [
    { key: "turbo", model_id: "mlx-community/whisper-large-v3-turbo", size_bytes: 1, installed: true },
    { key: "large-v3", model_id: "mlx-community/whisper-large-v3-mlx", size_bytes: 1, installed: true },
  ],
  existing_env: null,
  gpu: null,
  mode: "full",
  worker: { state: "ready", detail: null, worker_id: "wk_mac", ...w },
  action: null,
  ...o,
});
const mac: WorkerInfo = {
  id: "wk_mac", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: null, model: null, is_default: true, enabled: true,
  builtin: true, status: "ready", device: null, model_line: null, latency_ms: 1, last_seen_at: null,
};
const action = (o: Partial<HostAction>): HostAction => ({
  id: "act1", action: "setup", status: "running",
  steps: [
    { key: "python", label: "Checking Python", status: "done" },
    { key: "env", label: "Creating environment", status: "running" },
    { key: "install", label: "Installing mlx-whisper", status: "pending" },
    { key: "start", label: "Starting worker", status: "pending" },
  ],
  error: null, log_tail: null, ...o,
});

function mount(h: HostInfo) {
  vi.spyOn(api, "host").mockResolvedValue(h);
  act(() => setStateForTests({ host: h, hostStatus: "ok", workers: [mac] }));
  return render(<ThisMachineCard />);
}

describe("host view (27a)", () => {
  it("picks the state from the helper + worker", () => {
    expect(hostView(host(), null)).toBe("ready");
    expect(hostView(host({}, { state: "not_set_up" }), null)).toBe("missing");
    expect(hostView(host({ mode: "app-only" }, { state: "not_set_up" }), null)).toBe("apponly");
    expect(hostView(host({ platform: "linux" }, { state: "stopped" }), null)).toBe("linux");
    expect(hostView(host({}, { state: "error" }), null)).toBe("error");
    expect(hostView(host({}, { state: "setting_up" }), null)).toBe("busy");
    expect(hostView(host({ action: { id: "a", action: "start", status: "running" } }), null)).toBe("busy");
    expect(hostView(host({ helper: { online: false, last_seen: null } }), null)).toBe("offline");
    expect(hostView(host({ platform: "unknown", os: null }), null)).toBe("detecting");
    expect(hostView(host({ platform: "unknown", helper: { online: false, last_seen: null } }), null)).toBe("offline");
  });
  it("step progress counts done steps and half the running one", () => {
    expect(stepProgress(action({}))).toEqual({ n: 2, total: 4, pct: 38 });
    expect(stepProgress(null).total).toBe(0);
  });
});

describe("This machine card (27a)", () => {
  it("ready: chips + Remove with an inline confirm", async () => {
    const run = vi.spyOn(api, "hostAction").mockResolvedValue({ id: "act9" });
    vi.spyOn(api, "hostActionStatus").mockResolvedValue(action({ id: "act9", action: "uninstall", status: "running", steps: [] }));
    mount(host());
    expect(screen.getByText("macOS · Apple M5 Max · 36 GB")).toBeInTheDocument();
    // #71-3: the Worker line is the System chip + the worker it names
    expect(screen.getByText("Ready", { selector: ".schip" })).toBeInTheDocument();
    expect(screen.getByText("· This Mac · default")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove worker from this machine" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent(/~1.2 GB\). Models, recordings and jobs stay/);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Remove worker from this machine" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(run).toHaveBeenCalledWith("uninstall", undefined));
  });

  it("missing: Set up, plus Use my existing env when it is usable", async () => {
    const run = vi.spyOn(api, "hostAction").mockResolvedValue({ id: "act1" });
    vi.spyOn(api, "hostActionStatus").mockResolvedValue(action({}));
    mount(host({ existing_env: { path: "/Users/you/whisper-env", ok: true } }, { state: "not_set_up", worker_id: null }));
    expect(screen.getByText("Not set up", { selector: ".schip" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Use my existing ~/whisper-env" }));
    await waitFor(() => expect(run).toHaveBeenCalledWith("setup", true));
    // the running action shows its steps with Cancel
    expect(await screen.findByText("Setting up this Mac as a worker")).toBeInTheDocument();
    expect(await screen.findByText("step 2 of 4")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "38");
  });

  it("no existing-env button when the env isn't usable", () => {
    mount(host({ existing_env: { path: "/Users/you/whisper-env", ok: false } }, { state: "not_set_up", worker_id: null }));
    expect(screen.getByRole("button", { name: "Set up this Mac as a worker" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /existing/ })).toBeNull();
  });

  it("polls the action; when it ends, refreshes workers, health and host", async () => {
    const workers = vi.spyOn(api, "workers").mockResolvedValue({ workers: [mac], routing: { fallback: "next_ready" } });
    const health = vi.spyOn(api, "health").mockRejectedValue(new Error("x"));
    vi.spyOn(api, "hostAction").mockResolvedValue({ id: "act1" });
    const st = vi.spyOn(api, "hostActionStatus").mockResolvedValueOnce(action({})).mockResolvedValue(action({ status: "done", steps: action({}).steps.map((s) => ({ ...s, status: "done" })) }));
    mount(host({}, { state: "not_set_up", worker_id: null }));
    fireEvent.click(screen.getByRole("button", { name: "Set up this Mac as a worker" }));
    await waitFor(() => expect(st).toHaveBeenCalledTimes(2), { timeout: 3000 });
    await waitFor(() => expect(workers).toHaveBeenCalled());
    expect(health).toHaveBeenCalled();
  });

  it("a failed action says so, with the log", async () => {
    vi.spyOn(api, "hostAction").mockResolvedValue({ id: "act1" });
    vi.spyOn(api, "hostActionStatus").mockResolvedValue(action({ status: "failed", error: "pip failed", log_tail: "ERROR: no network" }));
    vi.spyOn(api, "workers").mockResolvedValue({ workers: [mac], routing: { fallback: "next_ready" } });
    vi.spyOn(api, "health").mockRejectedValue(new Error("x"));
    mount(host({}, { state: "not_set_up", worker_id: null }));
    fireEvent.click(screen.getByRole("button", { name: "Set up this Mac as a worker" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Setup failed: pip failed");
    expect(screen.getByText("ERROR: no network")).toBeInTheDocument();
  });

  it("409 and 503 explain themselves", async () => {
    const run = vi.spyOn(api, "hostAction").mockRejectedValueOnce(new ApiError(409, "busy")).mockRejectedValueOnce(new ApiError(503, "offline"));
    mount(host({}, { state: "not_set_up", worker_id: null }));
    fireEvent.click(screen.getByRole("button", { name: "Set up this Mac as a worker" }));
    expect(await screen.findByText("Another action is already running on this machine.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Set up this Mac as a worker" }));
    expect(await screen.findByText(/host helper is offline/)).toBeInTheDocument();
    expect(run).toHaveBeenCalledTimes(2);
  });

  it("helper offline: no actions, Run make up to enable", () => {
    mount(host({ helper: { online: false, last_seen: null } }, { state: "not_set_up", worker_id: null }));
    expect(screen.getByText("Host helper offline")).toBeInTheDocument();
    expect(screen.getByText(/to enable setting up/)).toHaveTextContent("Run make up to enable");
    expect(screen.queryByRole("button", { name: /Set up/ })).toBeNull();
  });

  it("platform unknown: detecting, no actions", () => {
    mount(host({ platform: "unknown", os: null, chip: null, memory_bytes: null }, { state: "not_set_up", worker_id: null }));
    expect(screen.getByText("Detecting this machine…")).toBeInTheDocument();
    expect(screen.getByText("not detected yet")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("app-only and Linux states", () => {
    const { unmount } = mount(host({ mode: "app-only" }, { state: "not_set_up", worker_id: null }));
    expect(screen.getByText(/App-only mode · this Mac isn't transcribing/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use this Mac as a worker too" })).toBeInTheDocument();
    unmount();
    const run = vi.spyOn(api, "hostAction").mockResolvedValue({ id: "g1" });
    vi.spyOn(api, "hostActionStatus").mockResolvedValue(action({ id: "g1", action: "start_gpu", steps: [] }));
    const linux = mount(host({ platform: "linux", os: "Linux", gpu: { vendor: "nvidia", name: "NVIDIA RTX 4070", docker_gpu: true }, models: [] }, { state: "stopped", worker_id: null }));
    expect(screen.getByText(/Linux · NVIDIA RTX 4070/)).toBeInTheDocument();
    expect(screen.getByText("builds and starts worker/cuda on the NVIDIA GPU")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Start the GPU worker" }));
    expect(run).toHaveBeenCalledWith("start_gpu", undefined);
    linux.unmount();
    mount(host({ platform: "linux", os: "Linux", gpu: { vendor: "nvidia", name: "NVIDIA RTX 4070", docker_gpu: true }, models: [] }, { state: "not_set_up", worker_id: null }));
    expect(screen.getByRole("button", { name: "Set up this machine as a GPU worker" })).toBeInTheDocument();
    expect(screen.queryByText(/this Mac/)).toBeNull();
  });

  it("error state shows the detail and offers Start", () => {
    mount(host({}, { state: "error", detail: "worker exited: ModuleNotFoundError" }));
    expect(screen.getByRole("alert")).toHaveTextContent("ModuleNotFoundError");
    expect(screen.getByRole("button", { name: "Start worker" })).toBeInTheDocument();
  });

  it("stays hidden when the backend has no host API", () => {
    vi.spyOn(api, "host").mockRejectedValue(new ApiError(404, "nope"));
    act(() => setStateForTests({ host: null, hostStatus: "absent" }));
    const { container } = render(<ThisMachineCard />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("#69 live updates", () => {
  it("no 15 s host poll; a workers/models change re-reads the host and shows it", async () => {
    const get = vi.spyOn(api, "host").mockResolvedValue(host());
    act(() => setStateForTests({ host: host(), hostStatus: "ok", workers: [mac] }));
    render(<ThisMachineCard />);
    await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
    get.mockResolvedValue(host({ chip: "Apple M6 Ultra" }));
    emitChange("models");
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
    expect(await screen.findByText(/Apple M6 Ultra/)).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------- A76: Restart / Stop + the Linux state
describe("A76 Restart / Stop", () => {
  const linuxHost = (w: Partial<HostInfo["worker"]> = {}) =>
    host({ platform: "linux", os: "Linux", chip: null, gpu: { vendor: "nvidia", name: "NVIDIA RTX 4070", docker_gpu: true }, models: [] }, { worker_id: "wk_gpu", ...w });
  const gpuRow: WorkerInfo = { ...mac, id: "wk_gpu", name: "GPU worker (this machine)", kind: "openai_compatible", builtin: false };
  const mountLinux = (h: HostInfo) => {
    vi.spyOn(api, "host").mockResolvedValue(h);
    act(() => setStateForTests({ host: h, hostStatus: "ok", workers: [gpuRow] }));
    return render(<ThisMachineCard />);
  };

  it("Linux ready: Restart and Stop, never Set up", () => {
    mountLinux(linuxHost());
    expect(screen.getByRole("button", { name: "Restart GPU worker" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop GPU worker" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Set up/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Start the GPU worker/ })).toBeNull();
  });

  it("Linux stopped: Start the GPU worker and a Stopped chip", () => {
    mountLinux(linuxHost({ state: "stopped", detail: "worker not running" }));
    expect(screen.getByRole("button", { name: "Start the GPU worker" })).toBeInTheDocument();
    expect(screen.getByText("Stopped", { selector: ".schip" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Stop GPU worker" })).toBeNull();
  });

  it("Restart and Stop both ask first: Restart says the container is re-created, Stop names Home Assistant", async () => {
    const run = vi.spyOn(api, "hostAction").mockResolvedValue({ id: "r1" });
    vi.spyOn(api, "hostActionStatus").mockResolvedValue(action({ id: "r1", action: "restart_gpu", steps: [] }));
    const { unmount } = mountLinux(linuxHost());
    fireEvent.click(screen.getByRole("button", { name: "Restart GPU worker" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent(/container is re-created.*models and data stay/);
    expect(run).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Restart" }));
    await waitFor(() => expect(run).toHaveBeenCalledWith("restart_gpu", undefined));
    unmount();
    run.mockClear();
    mountLinux(linuxHost());
    fireEvent.click(screen.getByRole("button", { name: "Stop GPU worker" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent(/Home Assistant/);
    expect(run).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(run).toHaveBeenCalledWith("stop_gpu", undefined));
  });

  it("refused while a job runs: says so, and Stop anyway sends force", async () => {
    const run = vi.spyOn(api, "hostAction")
      .mockRejectedValueOnce(new ApiError(409, "a job is running", "a job is running", { code: "jobs_running" }))
      .mockResolvedValueOnce({ id: "s1" });
    vi.spyOn(api, "hostActionStatus").mockResolvedValue(action({ id: "s1", action: "stop_gpu", steps: [] }));
    mountLinux(linuxHost());
    fireEvent.click(screen.getByRole("button", { name: "Stop GPU worker" }));
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(await screen.findByText(/A job is running on this worker/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Stop anyway" }));
    await waitFor(() => expect(run).toHaveBeenLastCalledWith("stop_gpu", undefined, true));
  });

  it("another action running stays the old message (not the job guard)", async () => {
    vi.spyOn(api, "hostAction").mockRejectedValue(new ApiError(409, "another action is running (setup)", null, { error: "x" }));
    mountLinux(linuxHost());
    fireEvent.click(screen.getByRole("button", { name: "Restart GPU worker" }));
    fireEvent.click(screen.getByRole("button", { name: "Restart" }));
    expect(await screen.findByText("Another action is already running on this machine.")).toBeInTheDocument();
    expect(screen.queryByText(/A job is running/)).toBeNull();
  });

  it("Mac ready: Restart worker and Stop worker next to Remove", async () => {
    const run = vi.spyOn(api, "hostAction").mockResolvedValue({ id: "m1" });
    vi.spyOn(api, "hostActionStatus").mockResolvedValue(action({ id: "m1", action: "restart", steps: [] }));
    mount(host());
    expect(screen.getByRole("button", { name: "Stop worker" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove worker from this machine" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Restart worker" }));
    await waitFor(() => expect(run).toHaveBeenCalledWith("restart", undefined));
  });
});
