import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode, useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { HostInfo, WorkerInfo, WorkerSetupCreated, WorkerSetupProgress, WorkerSetupStep } from "../api/types";
import { WorkerSetup } from "../components/WorkerSetup";
import { WorkersCard } from "../components/Workers";

const STEP_NAMES = [
  "Checking the machine",
  "Installing the worker",
  "Starting the worker",
  "Reaching it from this app",
  "Downloading the model",
  "Testing the connection",
];

const LOOPBACK = "this app is only reachable on 127.0.0.1, so a worker on another machine cannot call it back — set APP_BIND=0.0.0.0 in .env and run `make up` (or `make up-tls`), then print a new command";
const RETRY = "Lost contact with the app — retrying… The setup carries on; nothing is lost.";
const RETRY_2S = "Lost contact with the app — retrying every 2 s. The setup carries on; nothing is lost.";

const created = (o: Partial<WorkerSetupCreated> = {}): WorkerSetupCreated => ({
  id: "ws_1",
  target: "nvidia",
  name: "GPU worker",
  code: "KITE-7M42",
  expires_at: "2026-10-28T10:30:00Z",
  expires_in_s: 1800,
  app_url: "http://192.168.1.50:8010",
  command:
    "curl -fsSL http://192.168.1.50:8010/api/worker/install.sh | sh -s -- --code KITE-7M42 --app http://192.168.1.50:8010",
  plain_http: true,
  note: "Plain HTTP on your LAN: the code pairs that one machine with this app and expires in 30 minutes. Nothing leaves your network.",
  ...o,
});

const steps = (current: number, state: WorkerSetupStep["state"] = "current"): WorkerSetupStep[] =>
  STEP_NAMES.map((name, i) => ({
    n: i + 1,
    name,
    state: i + 1 < current ? "done" : i + 1 === current ? state : "pending",
    detail: null,
  }));

const progress = (o: Partial<WorkerSetupProgress> = {}): WorkerSetupProgress => ({
  id: "ws_1",
  target: "nvidia",
  name: "GPU worker",
  phase: "installing",
  step: 1,
  steps: steps(1),
  detail: null,
  pct: null,
  log_tail: [],
  elapsed_s: 0,
  machine: null,
  worker: null,
  error: null,
  expires_at: "2026-10-28T10:30:00Z",
  expires_in_s: 1790,
  ...o,
});

const workerRow = (o: Partial<WorkerInfo> = {}): WorkerInfo => ({
  id: "wk_old",
  name: "Old worker",
  kind: "openai_compatible",
  url: "http://192.168.1.60:9001/v1",
  has_token: true,
  token_hint: "••••3e9a",
  model: "large-v3-turbo",
  is_default: true,
  enabled: true,
  builtin: false,
  status: "ready",
  device: "RTX 3060",
  model_line: null,
  latency_ms: 44,
  last_seen_at: null,
  ...o,
});

/** Let every queued promise settle without moving a fake timer. */
const flush = async (n = 8) => {
  for (let i = 0; i < n; i++) await act(async () => { await Promise.resolve(); });
};

/** The footer's button (the header's ✕ is also named "Close"). */
const footerButton = (name: string) =>
  within(document.querySelector(".w50-lf") as HTMLElement).getByRole("button", { name });

/** Advance fake timers by `ms` and let the poll that fires resolve. */
const tick = async (ms = 1000) => {
  await act(async () => {
    vi.advanceTimersByTime(ms);
    await Promise.resolve();
    await Promise.resolve();
    await Promise.resolve();
  });
};

interface MountOpts {
  start?: Partial<WorkerSetupCreated>;
  startRejects?: unknown;
  poll?: () => Promise<WorkerSetupProgress>;
  cancel?: () => Promise<WorkerSetupProgress>;
}

function mount(opts: MountOpts = {}) {
  const start = vi
    .spyOn(api, "startWorkerSetup")
    .mockImplementation(async () => {
      if (opts.startRejects) throw opts.startRejects;
      return created(opts.start);
    });
  const poll = vi.spyOn(api, "workerSetup").mockImplementation(opts.poll ?? (async () => progress()));
  const cancel = vi.spyOn(api, "cancelWorkerSetup").mockImplementation(opts.cancel ?? (async () => progress({ phase: "cancelled", error: null })));
  vi.spyOn(api, "testWorker").mockResolvedValue({ ok: true, latency_ms: 44, device: "NVIDIA GeForce RTX 3060" });
  vi.spyOn(api, "workers").mockResolvedValue({ workers: [], routing: { fallback: "next_ready" } });
  const onClose = vi.fn();
  function Harness() {
    const [open, setOpen] = useState(true);
    if (!open) return <p>closed</p>;
    return (
      <WorkerSetup
        onClose={(id) => {
          onClose(id);
          setOpen(false);
        }}
      />
    );
  }
  const view = render(<Harness />);
  return { start, poll, cancel, onClose, ...view };
}

/** Open the automatic path and wait for the code screen. */
async function startAuto() {
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  await flush();
}

beforeEach(() => {
  act(() => setStateForTests({ host: null, hostStatus: "absent", hostError: null, workers: [], routing: { fallback: "next_ready" } }));
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("#50 S2 · 50a the chooser", () => {
  it("opens as the app's dialog with the three ways in and the recommended timings", () => {
    mount();
    const dlg = screen.getByRole("dialog", { name: "Add a worker" });
    expect(dlg).toHaveClass("li-dlg", "w50");
    expect(screen.getByText("How do you want to add a worker?")).toBeInTheDocument();
    // #67a1 (approved 6 Nov): the sub-line names the third way too.
    expect(screen.getByText("A worker is what does the transcribing: this machine, another one on your network, or a cloud service.")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Set up automatically/ })).toBeChecked();
    expect(screen.getByText(/~10 min · PC GPU/)).toBeInTheDocument();
    expect(screen.getByText(/~3 min · Mac/)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /I already run a worker/ })).not.toBeChecked();
    expect(screen.getByRole("button", { name: /Run this app on the worker machine itself → Set up this machine/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
  });

  it("on Linux, Start runs the same start_gpu action as the This machine card", async () => {
    act(() =>
      setStateForTests({
        host: { platform: "linux", os: "Linux", gpu: { vendor: "nvidia", name: "NVIDIA RTX 4070", docker_gpu: true } } as unknown as HostInfo,
        hostStatus: "ok",
      }),
    );
    const hostAction = vi.spyOn(api, "hostAction").mockResolvedValue({ id: "act_2" });
    mount();
    fireEvent.click(screen.getByRole("button", { name: /Set up this machine/ }));
    expect(screen.getByText(/Builds and starts the CUDA worker in Docker/)).toBeInTheDocument();
    expect(screen.queryByText(/This Mac has no NVIDIA GPU/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    await flush();
    expect(hostAction).toHaveBeenCalledWith("start_gpu");
  });

  it("cannot Start while the platform is unknown, and shows a neutral body (QA W2)", async () => {
    act(() => setStateForTests({ host: null, hostStatus: "ok", hostError: null }));
    mount();
    fireEvent.click(screen.getByRole("button", { name: /Set up this machine/ }));
    expect(screen.getByText("Checking this machine…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start" })).toBeNull();
    expect(screen.queryByText(/runs here, in Docker/)).toBeNull();
    expect(screen.queryByText(/runs here, in this app's folder/)).toBeNull();
  });

  it("on Linux without a GPU visible to Docker, Start is disabled with the reason", () => {
    act(() =>
      setStateForTests({
        host: { platform: "linux", os: "Linux", gpu: { vendor: "nvidia", name: "NVIDIA RTX 4070", docker_gpu: false } } as unknown as HostInfo,
        hostStatus: "ok",
      }),
    );
    mount();
    fireEvent.click(screen.getByRole("button", { name: /Set up this machine/ }));
    expect(screen.getByText(/Docker can't see the GPU on this machine/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start" })).toBeDisabled();
  });

  it("I already run a worker shows the shipped form, unchanged, and Back returns to the chooser", () => {
    mount();
    fireEvent.click(screen.getByRole("radio", { name: /I already run a worker/ }));
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.getByText("Connect to a worker that is already running")).toBeInTheDocument();
    expect(document.querySelector(".w50-lf")).toBeNull(); // the form carries its own Back/Save
    expect(screen.getByLabelText("Name")).toBeInTheDocument();
    expect(screen.getByLabelText("URL")).toBeInTheDocument();
    expect(screen.getByText(/The token travels in plain HTTP/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByText("How do you want to add a worker?")).toBeInTheDocument();
  });

  it("the target is chosen in the chooser and is what the setup is created with", async () => {
    vi.useFakeTimers();
    const { start } = mount();
    fireEvent.click(screen.getByRole("button", { name: "Mac · ~3 min" }));
    await startAuto();
    expect(start.mock.calls[0]?.[0]).toBe("mac");
    expect(screen.getByText("KITE-7M42")).toBeInTheDocument();
  });

  it("Intel Macs are told the MLX worker can't run there; an unknown chip says nothing", async () => {
    act(() => setStateForTests({ host: { platform: "darwin", os: "macOS", chip: "Intel(R) Core(TM) i7", memory_bytes: 16e9 } as unknown as HostInfo, hostStatus: "ok" }));
    mount();
    fireEvent.click(screen.getByRole("button", { name: /Set up this machine/ }));
    expect(screen.getByText("Intel Macs can't run the MLX worker — use an Apple Silicon Mac or a PC with an NVIDIA GPU.")).toBeInTheDocument();
    expect(screen.queryByText(/runs the worker on its GPU/)).toBeNull();
  });

  it("Set up this machine is a short body with one Start; Apple Silicon says it runs on the GPU", async () => {
    act(() =>
      setStateForTests({
        host: { platform: "darwin", os: "macOS", chip: "Apple M4", memory_bytes: 16e9 } as unknown as HostInfo,
        hostStatus: "ok",
      }),
    );
    const hostAction = vi.spyOn(api, "hostAction").mockResolvedValue({ id: "act_1" });
    mount();
    fireEvent.click(screen.getByRole("button", { name: /Set up this machine/ }));
    expect(screen.getByRole("heading", { name: "Set up this machine" })).toBeInTheDocument();
    expect(screen.getByText(/The worker runs here, in this app's folder, and this app talks to it on 127.0.0.1. Nothing to copy./)).toBeInTheDocument();
    expect(screen.getByText("This Mac runs the worker on its GPU (Apple Silicon, MLX).")).toBeInTheDocument();
    expect(screen.queryByText(/1× realtime/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    await flush();
    expect(hostAction).toHaveBeenCalledWith("setup");
    expect(await screen.findByText(/follow the progress in System → This machine/)).toBeInTheDocument();
    expect(footerButton("Close")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start" })).toBeNull();
  });
});

describe("#50 S2 · 50b the command and the expiring code", () => {
  it("shows one copy-only command, the code and a live countdown", async () => {
    vi.useFakeTimers();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    Object.defineProperty(window, "isSecureContext", { value: true, configurable: true });
    mount({ poll: () => new Promise<WorkerSetupProgress>(() => {}) });
    await startAuto();

    const cmd = screen.getByText(/curl -fsSL http:\/\/192\.168\.1\.50:8010\/api\/worker\/install\.sh/);
    expect(cmd.tagName).toBe("PRE");
    expect(screen.getByText("Run this on the other machine")).toBeInTheDocument();
    expect(screen.getByText("Ubuntu 22.04 or newer with an NVIDIA GPU, or a Mac with Python 3.10+.")).toBeInTheDocument();
    expect(screen.getByText("KITE-7M42")).toBeInTheDocument();
    expect(screen.getByText("Expires in 30:00")).toBeInTheDocument();
    expect(screen.getByText(/Plain HTTP on your LAN: the code pairs that one machine with this app/)).toBeInTheDocument();
    expect(screen.getByText("Waiting for that machine…")).toBeInTheDocument();

    await tick(1000);
    expect(screen.getByText("Expires in 29:59")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    await flush();
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining("--code KITE-7M42"));
    expect(screen.getByRole("button", { name: "Copied" })).toBeInTheDocument();
    await tick(1600);
    expect(screen.getByRole("button", { name: "Copy" })).toBeInTheDocument();
  });

  it("says how to copy when the clipboard is unavailable", async () => {
    vi.useFakeTimers();
    Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
    Object.defineProperty(window, "isSecureContext", { value: false, configurable: true });
    mount({ poll: () => new Promise<WorkerSetupProgress>(() => {}) });
    await startAuto();
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent("Select the command and copy it.");
  });

  it("turns the expiry amber under two minutes (colour plus words)", async () => {
    vi.useFakeTimers();
    mount({ start: { expires_in_s: 121 }, poll: () => new Promise<WorkerSetupProgress>(() => {}) });
    await startAuto();
    expect(screen.getByText("Expires in 2:01")).toBeInTheDocument();
    expect(screen.getByText("Expires in 2:01")).not.toHaveClass("low");
    await tick(2000);
    const low = screen.getByText("Expires in 1:59");
    expect(low).toHaveClass("low");
  });

  it("a loopback refusal is the server's own sentence, with no command shown", async () => {
    mount({ startRejects: new ApiError(409, LOOPBACK) });
    await startAuto();
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(LOOPBACK);
    expect(screen.queryByText(/curl -fsSL/)).toBeNull();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("still shows the code under StrictMode (the dev double-mount is not a close)", async () => {
    vi.useFakeTimers();
    vi.spyOn(api, "startWorkerSetup").mockResolvedValue(created());
    vi.spyOn(api, "workerSetup").mockImplementation(() => new Promise<WorkerSetupProgress>(() => {}));
    const cancel = vi.spyOn(api, "cancelWorkerSetup").mockResolvedValue(progress());
    render(
      <StrictMode>
        <WorkerSetup onClose={() => {}} />
      </StrictMode>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    await flush();
    expect(screen.getByText("KITE-7M42")).toBeInTheDocument();
    expect(cancel).not.toHaveBeenCalled();
  });

  it("closing while the create is in flight aborts it and cancels a setup that still answers (QA S1)", async () => {
    const { start, cancel, onClose } = mount();
    let resolveCreate: (c: WorkerSetupCreated) => void = () => {};
    let signal: AbortSignal | undefined;
    start.mockImplementation((_target, _name, s) => {
      signal = s;
      return new Promise<WorkerSetupCreated>((res) => {
        resolveCreate = res;
      });
    });

    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    await flush();
    expect(start.mock.calls[0]?.[0]).toBe("nvidia");
    expect(signal).toBeInstanceOf(AbortSignal);

    // Close the dialog (the X) while the POST is still pending: the code must not be left waiting.
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalled();
    expect(signal?.aborted).toBe(true);

    // The server answered anyway (a slow connection, or an abort that lost the race): cancel by id.
    await act(async () => {
      resolveCreate(created());
    });
    await flush();
    expect(cancel).toHaveBeenCalledWith("ws_1");
  });
});

describe("#50 S2 · 50c / 50i live progress", () => {
  it("does not poll before 1000 ms, then polls once", async () => {
    vi.useFakeTimers();
    const { poll } = mount();
    await startAuto();
    expect(poll).not.toHaveBeenCalled();
    await tick(999);
    expect(poll).not.toHaveBeenCalled();
    await tick(1);
    expect(poll).toHaveBeenCalledTimes(1);
  });

  it("a 404 from the progress route is a failure with the server's sentence, and polling stops", async () => {
    vi.useFakeTimers();
    const poll = vi.fn().mockRejectedValue(new ApiError(404, "no such setup"));
    mount({ poll });
    await startAuto();
    await tick(1000);
    expect(screen.getByRole("alert")).toHaveTextContent("no such setup");
    expect(screen.queryByText("Reconnecting…")).toBeNull();
    const calls = poll.mock.calls.length;
    await tick(5000);
    expect(poll).toHaveBeenCalledTimes(calls);
  });

  it("polls every second and patches the card in place: steps, detail, log tail, elapsed, Live", async () => {
    vi.useFakeTimers();
    const second = progress({
      phase: "starting",
      step: 3,
      steps: steps(3),
      detail: "worker listening on 0.0.0.0:9001",
      log_tail: ["$ docker compose up -d", "✓ image pulled (1.2 GB)", "✓ container started", "worker listening on 0.0.0.0:9001", "gpu: NVIDIA GeForce RTX 3060", "✓ ready"],
      elapsed_s: 42,
    });
    const poll = vi.fn()
      .mockResolvedValueOnce(progress({ phase: "installing", step: 2, steps: steps(2), detail: "0.8 / 1.2 GB", pct: 62, log_tail: ["$ docker compose up -d", "✓ image pulled (1.2 GB)"], elapsed_s: 12 }))
      .mockResolvedValue(second);
    mount({ poll });
    await startAuto();
    const dlg = screen.getByRole("dialog");

    await tick(1000);
    expect(poll).toHaveBeenCalledWith("ws_1");
    expect(screen.getByText("Step 2 of 6")).toBeInTheDocument();
    expect(screen.getByText("62% · 0.8 / 1.2 GB")).toBeInTheDocument();
    expect(screen.getByText("Live")).toBeInTheDocument();
    expect(screen.getByText(/✓ image pulled \(1\.2 GB\)/)).toBeInTheDocument();
    expect(screen.getByText("step 2 of 6 · 0:12")).toBeInTheDocument();
    expect(document.querySelector("[data-step-live]")).toHaveTextContent("Installing the worker");
    expect(screen.getByRole("dialog")).toBe(dlg); // patched, never replaced
    const log = document.querySelector(".w50-log") as HTMLPreElement;
    Object.defineProperty(log, "scrollHeight", { configurable: true, value: 120 });

    await tick(1000);
    // The same card advanced on its own; the old detail is gone and the new one is in its place.
    expect(screen.getByText("Step 3 of 6")).toBeInTheDocument();
    expect(screen.getByText("worker listening on 0.0.0.0:9001")).toBeInTheDocument();
    expect(screen.queryByText("62% · 0.8 / 1.2 GB")).toBeNull();
    expect(screen.getByText(/✓ container started/)).toBeInTheDocument();
    expect(screen.getByText("step 3 of 6 · 0:42")).toBeInTheDocument();
    expect(document.querySelector("[data-step-live]")).toHaveTextContent("Starting the worker");
    expect(screen.getByRole("dialog")).toBe(dlg);
    expect(log.scrollTop).toBe(120); // the tail follows the newest line
    // Only the last four lines are shown (a five-line tail drops its oldest line).
    expect((log.textContent ?? "").split("\n")).toHaveLength(4);
    expect((log.textContent ?? "").split("\n")[0]).toContain("✓ container started");
    // The step list is real and marks exactly one current step (50c accessibility).
    const stepsList = screen.getByRole("list", { name: "Setup steps" });
    expect(within(stepsList).getAllByRole("listitem")).toHaveLength(6);
    expect(within(stepsList).getByText("Starting the worker").closest("li")).toHaveAttribute("aria-current", "step");
    expect(screen.getByText("Setting it up — you can close this window; it carries on.")).toBeInTheDocument();
  });

  it("one failed poll shows Reconnecting…, freezes the steps and keeps the data; the next success restores Live", async () => {
    vi.useFakeTimers();
    const poll = vi.fn()
      .mockResolvedValueOnce(progress({ phase: "installing", step: 2, steps: steps(2), detail: "0.8 / 1.2 GB", pct: 62, elapsed_s: 12 }))
      .mockRejectedValueOnce(new ApiError(500, "boom"))
      .mockResolvedValueOnce(progress({ phase: "starting", step: 3, steps: steps(3), elapsed_s: 14 }));
    mount({ poll });
    await startAuto();
    await tick(1000);
    expect(screen.getByText("Live")).toBeInTheDocument();

    await tick(1000);
    expect(screen.getByText("Reconnecting…")).toBeInTheDocument();
    expect(screen.queryByText("Live")).toBeNull();
    expect(screen.getByText(RETRY)).toBeInTheDocument();
    // The card is kept exactly where it was.
    expect(screen.getByText("Step 2 of 6")).toBeInTheDocument();
    expect(screen.getByText("62% · 0.8 / 1.2 GB")).toBeInTheDocument();

    await tick(1000);
    expect(screen.getByText("Live")).toBeInTheDocument();
    expect(screen.queryByText("Reconnecting…")).toBeNull();
    expect(screen.getByText("Step 3 of 6")).toBeInTheDocument();
  });

  it("backs the retry off to 2 s after three failures, then recovers", async () => {
    vi.useFakeTimers();
    const poll = vi.fn()
      .mockRejectedValueOnce(new ApiError(500, "boom"))
      .mockRejectedValueOnce(new ApiError(500, "boom"))
      .mockRejectedValueOnce(new ApiError(500, "boom"))
      .mockResolvedValueOnce(progress({ phase: "installing", step: 2, steps: steps(2) }));
    mount({ poll });
    await startAuto();
    await tick(1000);
    await tick(1000);
    await tick(1000);
    expect(poll).toHaveBeenCalledTimes(3);
    // After the third failure the copy is honest about the 2 s retry (before it, it just says "retrying…").
    expect(screen.getByText(RETRY_2S)).toBeInTheDocument();
    await tick(1000); // 1 s after the third failure: the retry is now 2 s away
    expect(poll).toHaveBeenCalledTimes(3);
    await tick(1000);
    expect(poll).toHaveBeenCalledTimes(4);
    expect(screen.getByText("Live")).toBeInTheDocument();
  });

  it("a failed poll on the waiting screen says Reconnecting… too, and recovers", async () => {
    vi.useFakeTimers();
    const poll = vi.fn()
      .mockRejectedValueOnce(new ApiError(500, "boom"))
      .mockResolvedValue(progress({ phase: "waiting" }));
    mount({ poll });
    await startAuto();
    await tick(1000);
    expect(screen.getByText("Waiting for that machine…")).toBeInTheDocument();
    expect(screen.getByText(RETRY)).toBeInTheDocument();
    await tick(1000);
    expect(screen.queryByText(RETRY)).toBeNull();
  });

  it("stops polling on done and shows the new row with URL, GPU and speed; adding never changes the default", async () => {
    vi.useFakeTimers();
    const update = vi.spyOn(api, "updateWorker").mockResolvedValue(workerRow({ id: "wk_new", name: "GPU worker" }));
    const poll = vi.fn().mockResolvedValue(
      progress({
        phase: "done",
        step: 6,
        steps: steps(6, "done"),
        elapsed_s: 240,
        machine: { gpu: "NVIDIA GeForce RTX 3060 · 12 GB" },
        worker: { id: "wk_new", name: "GPU worker", url: "http://192.168.1.60:9001/v1", status: "ready" },
      }),
    );
    const { onClose } = mount({ poll });
    await startAuto();
    await tick(1000);
    await flush();

    expect(screen.getByText("Worker ready")).toBeInTheDocument();
    expect(screen.getByText(/It is in your list and healthy/)).toBeInTheDocument();
    expect(screen.getByText("GPU worker")).toBeInTheDocument();
    expect(screen.getByText("192.168.1.60:9001 · NVIDIA GeForce RTX 3060 · 12 GB")).toBeInTheDocument();
    expect(screen.getByText("44 ms")).toBeInTheDocument();
    expect(screen.getByText(/The worker answers over plain HTTP on your LAN/)).toBeInTheDocument();
    expect(update).not.toHaveBeenCalled(); // 50d: proposed, never imposed

    const calls = poll.mock.calls.length;
    await tick(5000);
    expect(poll).toHaveBeenCalledTimes(calls); // done stops the interval

    fireEvent.click(screen.getByRole("button", { name: "Make it the default" }));
    await flush();
    expect(update).toHaveBeenCalledWith("wk_new", { is_default: true });
    expect(onClose).toHaveBeenCalledWith("wk_new");
  });

  it("Close on done also hands the new worker back for the row highlight", async () => {
    vi.useFakeTimers();
    const poll = vi.fn().mockResolvedValue(
      progress({ phase: "done", step: 6, steps: steps(6, "done"), worker: { id: "wk_new", name: "GPU worker", url: "http://192.168.1.60:9001/v1", status: "ready" } }),
    );
    const { onClose } = mount({ poll });
    await startAuto();
    await tick(1000);
    await flush();
    fireEvent.click(footerButton("Close"));
    expect(onClose).toHaveBeenCalledWith("wk_new");
  });

  it("a failed setup shows the server's sentence and stops polling", async () => {
    vi.useFakeTimers();
    const sentence = "The worker runs on that machine, but this app can't reach it at 192.168.1.60:9001. Open port 9001 on that machine's firewall, or check that both machines are on the same network.";
    const poll = vi.fn().mockResolvedValue(progress({ phase: "failed", step: 4, steps: steps(4, "failed"), error: sentence }));
    mount({ poll });
    await startAuto();
    await tick(1000);
    expect(screen.getByRole("alert")).toHaveTextContent(sentence);
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    const calls = poll.mock.calls.length;
    await tick(5000);
    expect(poll).toHaveBeenCalledTimes(calls);
  });

  it("an expired code stops the interval and offers a new command", async () => {
    vi.useFakeTimers();
    const sentence = "That pairing code expired before the other machine called back — print a new command in the app.";
    const poll = vi.fn().mockResolvedValue(progress({ phase: "expired", error: sentence }));
    mount({ poll });
    await startAuto();
    await tick(1000);
    expect(screen.getByRole("alert")).toHaveTextContent(sentence);
    expect(screen.getByRole("button", { name: "Copy a new command" })).toBeInTheDocument();
    const calls = poll.mock.calls.length;
    await tick(5000);
    expect(poll).toHaveBeenCalledTimes(calls);
  });

  it("Cancel calls the cancel route, stops polling and keeps the dialog up", async () => {
    vi.useFakeTimers();
    const { cancel, poll } = mount();
    await startAuto();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await flush();
    expect(cancel).toHaveBeenCalledWith("ws_1");
    expect(screen.getByText(/Setup cancelled\. This app stopped waiting and the code is no longer valid/)).toBeInTheDocument();
    expect(poll).not.toHaveBeenCalled(); // no poll was due yet, and none is scheduled after Cancel
    await tick(5000);
    expect(poll).not.toHaveBeenCalled();
  });

  it("Cancel uses the server's terminal answer: a setup that just finished shows Worker ready, not Setup cancelled (QA W1)", async () => {
    vi.useFakeTimers();
    const finished = progress({
      phase: "done",
      step: 6,
      steps: steps(6, "done"),
      elapsed_s: 240,
      machine: { gpu: "NVIDIA GeForce RTX 3060 · 12 GB" },
      worker: { id: "wk_new", name: "whisper-gpu", url: "http://192.168.1.60:9001/v1", status: "ready" },
    });
    const { cancel } = mount({ cancel: async () => finished });
    await startAuto();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await flush();
    expect(cancel).toHaveBeenCalledWith("ws_1");
    expect(screen.getByText("Worker ready")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Make it the default" })).toBeInTheDocument();
    expect(screen.queryByText(/Setup cancelled/)).toBeNull();
  });

  it("closing the dialog stops the interval (X and Escape)", async () => {
    vi.useFakeTimers();
    const { onClose, poll, cancel } = mount();
    await startAuto();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalled();
    expect(cancel).toHaveBeenCalledWith("ws_1"); // closing the code view discards the waiting code
    expect(screen.queryByRole("dialog")).toBeNull();
    await tick(5000);
    expect(poll).not.toHaveBeenCalled();
  });

  it("Escape closes the dialog and stops the interval too", async () => {
    vi.useFakeTimers();
    const { onClose, poll, cancel } = mount();
    await startAuto();
    fireEvent.keyDown(document, { key: "Escape" });
    await flush();
    expect(onClose).toHaveBeenCalled();
    expect(cancel).toHaveBeenCalledWith("ws_1");
    expect(screen.queryByRole("dialog")).toBeNull();
    await tick(5000);
    expect(poll).not.toHaveBeenCalled();
  });
});

describe("#50 S2 · 50g no token is ever rendered", () => {
  it("ignores a token in the create answer and in progress", async () => {
    vi.useFakeTimers();
    const secret = "tok_super_secret_do_not_render";
    const poll = vi.fn().mockResolvedValue(
      progress({
        phase: "done",
        step: 6,
        steps: steps(6, "done"),
        worker: { id: "wk_new", name: "GPU worker", url: "http://192.168.1.60:9001/v1", status: "ready", token: secret } as never,
      }),
    );
    mount({ start: { token: secret } as never, poll });
    await startAuto();
    expect(document.body.textContent).not.toContain(secret);
    await tick(1000);
    await flush();
    expect(screen.getByText("Worker ready")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(secret);
  });
});

describe("#50 S2 · 50h phone structure", () => {
  it("the command is a <pre> with the Copy button after it, so Copy can sit full width under it", async () => {
    vi.useFakeTimers();
    mount();
    await startAuto();
    const pre = screen.getByText(/curl -fsSL/);
    const wrap = pre.closest(".w50-cmdwrap") as HTMLElement;
    expect(wrap).not.toBeNull();
    expect(wrap.querySelector("pre.w50-cmd")).toBe(pre);
    expect(pre.nextElementSibling).toBe(screen.getByRole("button", { name: "Copy" }));
    // The dialog is the app's own shell, which is the bottom sheet at ≤700.
    expect(screen.getByRole("dialog")).toHaveClass("li-dlg");
  });
});

describe("#50 S2 · the shipped worker card", () => {
  it("Add worker opens the wizard; closing after done highlights the new row", async () => {
    vi.useFakeTimers();
    act(() => setStateForTests({ workers: [workerRow()], routing: { fallback: "next_ready" } }));
    vi.spyOn(api, "workers").mockResolvedValue({
      workers: [workerRow(), workerRow({ id: "wk_new", name: "Studio GPU", is_default: false })],
      routing: { fallback: "next_ready" },
    });
    vi.spyOn(api, "startWorkerSetup").mockResolvedValue(created());
    vi.spyOn(api, "workerSetup").mockResolvedValue(
      progress({
        phase: "done",
        step: 6,
        steps: steps(6, "done"),
        worker: { id: "wk_new", name: "Studio GPU", url: "http://192.168.1.60:9001/v1", status: "ready" },
      }),
    );
    vi.spyOn(api, "testWorker").mockResolvedValue({ ok: true, latency_ms: 44, device: "RTX 3060" });

    render(<WorkersCard />);
    fireEvent.click(screen.getByRole("button", { name: "Add worker" }));
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    await flush();
    await tick(1000);
    await flush();
    fireEvent.click(footerButton("Close"));
    await flush();

    expect(screen.queryByRole("dialog")).toBeNull();
    const row = screen.getByText("Studio GPU").closest("li");
    expect(row).toHaveClass("fresh");
  });

  it("a backdrop mousedown closes the wizard and returns focus to Add worker, never <body> (QA D1)", async () => {
    act(() => setStateForTests({ workers: [workerRow()], routing: { fallback: "next_ready" } }));
    render(<WorkersCard />);
    const add = screen.getByRole("button", { name: "Add worker" });
    fireEvent.click(add);
    await screen.findByRole("dialog", { name: "Add a worker" });
    add.focus();
    expect(document.activeElement).toBe(add);

    const back = document.querySelector(".li-back") as HTMLElement;
    // Mutation-resistant: the handler must cancel the mousedown default, not only refocus later.
    expect(fireEvent.mouseDown(back)).toBe(false);
    fireEvent.click(back);

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(add).toHaveFocus());
    expect(document.activeElement).not.toBe(document.body);
  });
});
