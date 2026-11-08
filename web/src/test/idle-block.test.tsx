/** MI · S3 (#64n–p): the Unload when idle block, the Settings pointer and the WorkerForm panel. */
import { CHANGE_DEBOUNCE_MS } from "../api/changes";
import { emitChange } from "./changeFeed";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { IdleKindState, WorkerIdle, WorkerInfo } from "../api/types";
import { IdleBlock, IDLE_POLL_MS } from "../components/IdleBlock";
import { WorkerForm } from "../components/WorkerForm";
import { SettingsCard, WorkerCard } from "../pages/System";
import { IDLE_OPTIONS } from "../lib/idle";

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const K = (o: Partial<IdleKindState> = {}): IdleKindState => ({
  supported: true, reason: null, minutes: 5, default: 5, floor: 0, loaded: false, busy: false, models: [], vram_mb: null, last_used_at: null, idle_for_s: null, unloads_in_s: null, ...o,
});
const W = (o: Partial<WorkerIdle> = {}, kinds: Partial<WorkerIdle["kinds"]> = {}): WorkerIdle => ({
  worker_id: "w1", worker_name: "gpu-laptop", mode: "worker", saved: true, options: IDLE_OPTIONS, read_at: "2026-10-31T10:00:00Z",
  ...o,
  kinds: {
    whisper: K({ loaded: true, models: ["large-v3-turbo"], vram_mb: 2200, unloads_in_s: 239 }),
    text: K({ models: [] }),
    tts: K({ minutes: 30, default: 30 }),
    ...kinds,
  },
});
const LEGACY = (): WorkerIdle =>
  W({ mode: "legacy", worker_name: "This Mac" }, {
    whisper: K({ default: null, loaded: false }),
    text: { supported: false, reason: "worker_update_needed" },
    tts: { supported: false, reason: "worker_update_needed" },
  });
const err = (status: number, body: object) => new ApiError(status, String((body as { error?: string }).error ?? status), typeof (body as { detail?: unknown }).detail === "string" ? (body as { detail: string }).detail : null, body);
const sel = (name: string) => screen.getByRole("combobox", { name }) as HTMLSelectElement;
const optionTexts = (s: HTMLSelectElement) => [...s.options].map((o) => o.textContent);

describe("IdleBlock · worker mode", () => {
  it("one labelled select per kind, the status lines and the 64o line", async () => {
    vi.spyOn(api.workers.idle, "get").mockResolvedValue(W());
    render(<IdleBlock workerId="w1" />);
    const wh = await screen.findByRole("combobox", { name: "Unload Whisper after" });
    expect((wh as HTMLSelectElement).value).toBe("5");
    expect(sel("Unload Text model after").value).toBe("5");
    expect(sel("Unload Voice model after").value).toBe("30");
    expect(optionTexts(wh as HTMLSelectElement)).toContain("Never — keep it loaded");
    expect(screen.getByRole("group", { name: "Unload when idle" })).toBeInTheDocument();
    expect(screen.getByText("loaded now · unloads in about 4 min")).toBeInTheDocument();
    expect(screen.getByText("not loaded · loads on the next clean-up")).toBeInTheDocument();
    expect(screen.getByText("large-v3-turbo · default 5 min")).toBeInTheDocument();
    expect(screen.getByText(/when Whisper, the text model or LM Studio needs space on the graphics card, an idle voice model is unloaded first, even before its 30 min are up/)).toBeInTheDocument();
    expect(screen.getByText(/Saved on the worker\./)).toBeInTheDocument();
  });

  it("Never: saved on change, then the amber held memory", async () => {
    vi.spyOn(api.workers.idle, "get").mockResolvedValue(W());
    const put = vi.spyOn(api.workers.idle, "put").mockResolvedValue(W({}, { tts: K({ minutes: "never", default: 30, loaded: true, vram_mb: 3300 }) }));
    render(<IdleBlock workerId="w1" />);
    fireEvent.change(await screen.findByRole("combobox", { name: "Unload Voice model after" }), { target: { value: "never" } });
    await waitFor(() => expect(put).toHaveBeenCalledWith("w1", { tts: "never" }));
    expect(await screen.findByText("Saved")).toHaveAttribute("aria-live", "polite");
    expect(sel("Unload Voice model after").value).toBe("never");
    expect(screen.getByText("loaded now · stays loaded")).toBeInTheDocument();
    expect(screen.getByText("· holds about 3.3 GB of GPU memory")).toHaveClass("am");
  });

  it("rolls back and says why on an error (the 422 detail next to its select)", async () => {
    vi.spyOn(api.workers.idle, "get").mockResolvedValue(W());
    vi.spyOn(api.workers.idle, "put").mockRejectedValue(err(422, { error: "invalid_idle", field: "whisper", detail: "use a whole number of minutes 1–1440, or \"never\"" }));
    render(<IdleBlock workerId="w1" />);
    fireEvent.change(await screen.findByRole("combobox", { name: "Unload Whisper after" }), { target: { value: "15" } });
    const a = await screen.findByRole("alert");
    expect(a).toHaveTextContent('Not saved: use a whole number of minutes 1–1440, or "never".');
    expect(sel("Unload Whisper after").value).toBe("5");
    // on the Whisper row, next to its select
    expect(a.closest(".irow")).toContainElement(sel("Unload Whisper after"));
  });

  it("kind_unsupported: rolls back, explains and re-reads", async () => {
    const get = vi.spyOn(api.workers.idle, "get")
      .mockResolvedValueOnce(W())
      .mockResolvedValue(W({}, { text: { supported: false, reason: "worker_update_needed" } }));
    vi.spyOn(api.workers.idle, "put").mockRejectedValue(err(409, { error: "kind_unsupported", kind: "text", detail: "…" }));
    render(<IdleBlock workerId="w1" />);
    fireEvent.change(await screen.findByRole("combobox", { name: "Unload Text model after" }), { target: { value: "10" } });
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByRole("combobox", { name: "Unload Text model after" })).toBeNull());
    expect(screen.getByText("update this worker to set it")).toBeInTheDocument();
  });

  it("an unsupported kind shows — and the reason, no select", async () => {
    vi.spyOn(api.workers.idle, "get").mockResolvedValue(W({}, { tts: { supported: false, reason: "not_on_this_worker" } }));
    render(<IdleBlock workerId="w1" place="the Mac's memory" />);
    await screen.findByRole("combobox", { name: "Unload Whisper after" });
    expect(screen.queryByRole("combobox", { name: "Unload Voice model after" })).toBeNull();
    expect(screen.getByText("no voice model on this worker")).toBeInTheDocument();
    expect(screen.getByText(/needs space on the Mac's memory, an idle model is freed first/)).toBeInTheDocument();
  });

  it("idle: null (no usable kinds) reads as can't read, not as empty selects", async () => {
    vi.spyOn(api.workers.idle, "get").mockResolvedValue({ ...W(), kinds: { whisper: { supported: false, reason: "worker_update_needed" }, text: { supported: false, reason: "worker_update_needed" }, tts: { supported: false, reason: "worker_update_needed" } } });
    render(<IdleBlock workerId="w1" />);
    expect(await screen.findByText("— can't read this worker's timers right now")).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("offline / older app", async () => {
    vi.spyOn(api.workers.idle, "get").mockRejectedValueOnce(err(503, { error: "worker_offline", detail: "x" }));
    const { unmount } = render(<IdleBlock workerId="w1" />);
    expect(await screen.findByText(/the worker is offline/)).toBeInTheDocument();
    unmount();
    vi.spyOn(api.workers.idle, "get").mockRejectedValueOnce(err(404, { detail: "Not Found" }));
    render(<IdleBlock workerId="w1" fallback={<span>after 5 min idle</span>} />);
    expect(await screen.findByText("after 5 min idle")).toBeInTheDocument();
  });
});

describe("IdleBlock · legacy mode", () => {
  it("only Whisper is editable, Never is not offered, text/voice say update", async () => {
    vi.spyOn(api.workers.idle, "get").mockResolvedValue(LEGACY());
    render(<IdleBlock workerId="w1" />);
    const wh = (await screen.findByRole("combobox", { name: "Unload Whisper after" })) as HTMLSelectElement;
    expect(optionTexts(wh)).not.toContain("Never — keep it loaded");
    expect(screen.getAllByRole("combobox")).toHaveLength(1);
    expect(screen.getAllByText("update this worker to set it")).toHaveLength(2);
    expect(screen.getByText(/Saved in the app and sent to this worker/)).toBeInTheDocument();
  });
  it("a legacy 0 or fraction is shown as an extra option", async () => {
    vi.spyOn(api.workers.idle, "get").mockResolvedValue(W({ mode: "legacy" }, { whisper: K({ minutes: 0.5, default: null }), text: { supported: false, reason: "worker_update_needed" }, tts: { supported: false, reason: "worker_update_needed" } }));
    render(<IdleBlock workerId="w1" />);
    const wh = (await screen.findByRole("combobox", { name: "Unload Whisper after" })) as HTMLSelectElement;
    expect(wh.value).toBe("0.5");
    expect(optionTexts(wh)[0]).toBe("30 s");
  });
});

describe("IdleBlock · countdown", () => {
  it("counts down locally; re-reads on a workers/models change event (#69), not on a timer", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "setTimeout", "clearTimeout", "Date"] });
    vi.setSystemTime(new Date("2026-10-31T10:00:00Z"));
    // First read: 239 s left. Later reads fail (the worker went away), so only the local countdown moves.
    const get = vi.spyOn(api.workers.idle, "get").mockResolvedValueOnce(W()).mockRejectedValue(err(503, { error: "worker_offline" }));
    render(<IdleBlock workerId="w1" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByText("loaded now · unloads in about 4 min")).toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(IDLE_POLL_MS * 8); }); // 120 s
    expect(get).toHaveBeenCalledTimes(1); // no timer poll
    expect(screen.getByText("loaded now · unloads in about 2 min")).toBeInTheDocument();
    emitChange("models");
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(get).toHaveBeenCalledTimes(2);
    await act(async () => { await vi.advanceTimersByTimeAsync(IDLE_POLL_MS * 8); }); // 240 s
    expect(screen.getByText("loaded now · unloading now")).toBeInTheDocument();
  });
  it("does not re-read while the page is hidden", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "setTimeout", "clearTimeout", "Date"] });
    const vis = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    const get = vi.spyOn(api.workers.idle, "get").mockResolvedValue(W());
    render(<IdleBlock workerId="w1" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(IDLE_POLL_MS * 3); });
    expect(get).toHaveBeenCalledTimes(1);
    vis.mockReturnValue("visible");
    await act(async () => { document.dispatchEvent(new Event("visibilitychange")); await vi.advanceTimersByTimeAsync(0); });
    expect(get).toHaveBeenCalledTimes(2);
  });
});

const settings = { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto" as const };
const worker = (o: Partial<WorkerInfo> = {}): WorkerInfo => ({
  id: "w1", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: "••••0000", model: null, is_default: true, enabled: true, builtin: true,
  status: "ready", device: null, model_line: null, latency_ms: 3, last_seen_at: null, models_capable: true, models: [], ...o,
});

describe("64p · Settings pointer", () => {
  it("replaces the global row with a pointer and the default worker's values", async () => {
    act(() => setStateForTests({ settings, workers: [worker()] }));
    vi.spyOn(api.workers.idle, "get").mockResolvedValue(LEGACY());
    render(<SettingsCard />);
    expect(screen.queryByLabelText("Model idle unload")).toBeNull();
    expect(screen.getByText("Set per model on each worker")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Machines & models" })).toHaveAttribute("href", "#/system?tab=workers");
    expect(await screen.findByText("· This Mac: Whisper 5 min")).toBeInTheDocument();
    // nothing to save: the idle value is no longer part of this form
    expect(screen.getByRole("button", { name: "✓ Saved" })).toBeDisabled();
  });

  it("re-reads when its tab becomes active or the page comes back visible — never while hidden, no polling", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    act(() => setStateForTests({ settings, workers: [worker()] }));
    const vis = vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    const get = vi.spyOn(api.workers.idle, "get")
      .mockResolvedValueOnce(LEGACY())
      .mockResolvedValue(W({ worker_name: "This Mac" }, { whisper: K({ minutes: 15 }), tts: { supported: false, reason: "not_on_this_worker" } }));
    const { rerender } = render(<SettingsCard active={false} />);
    expect(await screen.findByText("· This Mac: Whisper 5 min")).toBeInTheDocument();
    expect(get).toHaveBeenCalledTimes(1);
    // hidden System tab: neither a timer nor a visibility change reads
    act(() => { vi.advanceTimersByTime(IDLE_POLL_MS * 4); });
    act(() => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(get).toHaveBeenCalledTimes(1);
    // the Storage & access tab opens: one fresh read, the new value shows
    rerender(<SettingsCard active />);
    expect(await screen.findByText("· This Mac: Whisper 15 min, text model 5 min")).toBeInTheDocument();
    expect(get).toHaveBeenCalledTimes(2);
    act(() => { vi.advanceTimersByTime(IDLE_POLL_MS * 4); });
    expect(get).toHaveBeenCalledTimes(2);
    // browser tab hidden → no read; back visible → one read
    vis.mockReturnValue("hidden");
    act(() => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(get).toHaveBeenCalledTimes(2);
    vis.mockReturnValue("visible");
    act(() => { document.dispatchEvent(new Event("visibilitychange")); });
    await waitFor(() => expect(get).toHaveBeenCalledTimes(3));
  });
});

describe("WorkerForm · remote workers", () => {
  it("a saved model-managing worker gets the block; a plain server does not", async () => {
    vi.spyOn(api, "workerModels").mockResolvedValue({ models: [] });
    const get = vi.spyOn(api.workers.idle, "get").mockResolvedValue(W());
    const gpu = worker({ id: "w2", name: "gpu-laptop", kind: "openai_compatible", builtin: false, is_default: false, model: "turbo" });
    const { unmount } = render(<WorkerForm initial={gpu} existing onDone={() => {}} />);
    const form = screen.getByRole("form", { name: "Edit gpu-laptop" });
    expect(await within(form).findByRole("combobox", { name: "Unload Voice model after" })).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith("w2", expect.any(AbortSignal));
    unmount();
    get.mockClear();
    render(<WorkerForm initial={{ ...gpu, models_capable: false }} existing onDone={() => {}} />);
    expect(screen.queryByText(/Unload when idle/)).toBeNull();
    expect(get).not.toHaveBeenCalled();
  });
});

const deferred = <T,>() => {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((a, b) => { resolve = a; reject = b; });
  return { promise, resolve, reject };
};

describe("IdleBlock · review fixes (W1–W3, S1–S4)", () => {
  it("W2/W3: the select keeps focus while saving (aria-disabled), a second change is ignored, Saved goes into a persistent polite region", async () => {
    vi.spyOn(api.workers.idle, "get").mockResolvedValue(W());
    const d = deferred<WorkerIdle>();
    const put = vi.spyOn(api.workers.idle, "put").mockReturnValue(d.promise);
    render(<IdleBlock workerId="w1" />);
    const wh = (await screen.findByRole("combobox", { name: "Unload Whisper after" })) as HTMLSelectElement;
    const live = wh.closest(".irow")!.querySelector("[aria-live=polite]")!;
    expect(live).toBeInTheDocument();
    expect(live).toBeEmptyDOMElement();
    wh.focus();
    fireEvent.change(wh, { target: { value: "15" } });
    expect(wh).not.toBeDisabled();
    expect(wh).toHaveAttribute("aria-disabled", "true");
    expect(document.activeElement).toBe(wh);
    fireEvent.change(wh, { target: { value: "30" } });
    expect(put).toHaveBeenCalledTimes(1);
    expect(wh.value).toBe("15");
    await act(async () => { d.resolve(W({}, { whisper: K({ minutes: 15 }) })); });
    expect(wh).not.toHaveAttribute("aria-disabled");
    expect(document.activeElement).toBe(wh);
    expect(wh.closest(".irow")!.querySelector("[aria-live=polite]")).toBe(live);
    expect(live).toHaveTextContent("Saved");
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("S4: an event during a PUT waits for it (W1) and does not flip the select", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "setTimeout", "clearTimeout", "Date"] });
    // the poll during the save still answers the old 5 min
    const get = vi.spyOn(api.workers.idle, "get").mockResolvedValue(W());
    const d = deferred<WorkerIdle>();
    vi.spyOn(api.workers.idle, "put").mockReturnValue(d.promise);
    render(<IdleBlock workerId="w1" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    const wh = sel("Unload Whisper after");
    fireEvent.change(wh, { target: { value: "60" } });
    emitChange("workers"); // #69: a change event arrives during the PUT: it waits (W1), nothing is read yet
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS * 3); });
    expect(get).toHaveBeenCalledTimes(1);
    expect(wh.value).toBe("60");
    get.mockResolvedValue(W({}, { whisper: K({ minutes: 60 }) }));
    await act(async () => { d.resolve(W({}, { whisper: K({ minutes: 60 }) })); await vi.advanceTimersByTimeAsync(0); });
    // …and is read once the save settles, with no second event.
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(get).toHaveBeenCalledTimes(2);
    expect(wh.value).toBe("60");
  });

  it("S1: unmount during a save — no state updates, no re-read, no React warning", async () => {
    const errSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const get = vi.spyOn(api.workers.idle, "get").mockResolvedValue(W());
    const d = deferred<WorkerIdle>();
    vi.spyOn(api.workers.idle, "put").mockReturnValue(d.promise);
    const { unmount } = render(<IdleBlock workerId="w1" />);
    fireEvent.change(await screen.findByRole("combobox", { name: "Unload Whisper after" }), { target: { value: "10" } });
    unmount();
    await act(async () => { d.reject(err(503, { error: "worker_offline" })); });
    expect(get).toHaveBeenCalledTimes(1); // the 503 re-read is skipped once unmounted
    expect(errSpy).not.toHaveBeenCalled();
  });

  it("S2: unmount aborts the read in flight", async () => {
    let sig: AbortSignal | undefined;
    vi.spyOn(api.workers.idle, "get").mockImplementation((_id, s) => { sig = s; return new Promise(() => {}); });
    const { unmount } = render(<IdleBlock workerId="w1" />);
    expect(sig?.aborted).toBe(false);
    unmount();
    expect(sig?.aborted).toBe(true);
  });

  it("S4: a 503 on save rolls back, says offline, then re-reads and shows the worker's value", async () => {
    const get = vi.spyOn(api.workers.idle, "get")
      .mockResolvedValueOnce(W())
      .mockResolvedValue(W({}, { whisper: K({ minutes: 10 }) })); // the worker had applied it after all
    vi.spyOn(api.workers.idle, "put").mockRejectedValue(err(503, { error: "worker_offline" }));
    render(<IdleBlock workerId="w1" />);
    fireEvent.change(await screen.findByRole("combobox", { name: "Unload Whisper after" }), { target: { value: "10" } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Not saved: the worker isn't reachable right now. Try again when it is back.");
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(sel("Unload Whisper after").value).toBe("10"));
  });

  it("S4: worker_refused and never_unsupported read in plain words on the row", async () => {
    vi.spyOn(api.workers.idle, "get").mockResolvedValue(W());
    vi.spyOn(api.workers.idle, "put")
      .mockRejectedValueOnce(err(502, { error: "worker_refused", worker: { error: "idle_not_saved", detail: "disk full" } }))
      .mockRejectedValueOnce(err(409, { error: "never_unsupported", detail: "x" }));
    render(<IdleBlock workerId="w1" />);
    const tx = (await screen.findByRole("combobox", { name: "Unload Text model after" })) as HTMLSelectElement;
    fireEvent.change(tx, { target: { value: "30" } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Not saved: the worker refused (disk full).");
    await waitFor(() => expect(tx).not.toHaveAttribute("aria-disabled"));
    expect(tx.value).toBe("5");
    fireEvent.change(tx, { target: { value: "never" } });
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Not saved: this worker can't keep a model loaded until it is updated."));
    await waitFor(() => expect(sel("Unload Text model after").value).toBe("5"));
  });

  it("S3: back from a hidden tab, the countdown moves at once", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "setTimeout", "clearTimeout", "Date"] });
    vi.setSystemTime(new Date("2026-10-31T10:00:00Z"));
    const vis = vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    // later reads never answer: only the local beat can move the line
    vi.spyOn(api.workers.idle, "get").mockResolvedValueOnce(W()).mockReturnValue(new Promise(() => {}));
    render(<IdleBlock workerId="w1" />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByText("loaded now · unloads in about 4 min")).toBeInTheDocument();
    vis.mockReturnValue("hidden");
    await act(async () => { await vi.advanceTimersByTimeAsync(130_000); });
    expect(screen.getByText("loaded now · unloads in about 4 min")).toBeInTheDocument();
    vis.mockReturnValue("visible");
    await act(async () => { document.dispatchEvent(new Event("visibilitychange")); await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByText("loaded now · unloads in about 2 min")).toBeInTheDocument();
  });
});

describe("W1 · the memory wording follows the hardware, not the worker's kind", () => {
  afterEach(() => act(() => setStateForTests({ host: null, workers: null })));
  const host = (platform: "darwin" | "linux") =>
    ({ helper: { online: true, last_seen: null }, os: null, chip: null, memory_bytes: null, platform, lmstudio: { found: false, path: null }, models: [], existing_env: null, gpu: null }) as unknown as NonNullable<Parameters<typeof setStateForTests>[0]["host"]>;
  const neverTts = () => W({}, { tts: K({ minutes: "never", loaded: true, vram_mb: 3300 }) });

  it("a native CUDA worker (remote, models-capable) says GPU memory and the graphics card", async () => {
    vi.spyOn(api, "workerModels").mockResolvedValue({ models: [] });
    vi.spyOn(api.workers.idle, "get").mockResolvedValue(neverTts());
    act(() => setStateForTests({ host: host("darwin") }));
    const cuda = worker({ id: "w3", name: "gpu-laptop", kind: "native", builtin: false, is_default: false, device: "cuda" });
    render(<WorkerForm initial={cuda} existing onDone={() => {}} />);
    expect(await screen.findByText("· holds about 3.3 GB of GPU memory")).toBeInTheDocument();
    expect(screen.getByText(/needs space on the graphics card/)).toBeInTheDocument();
    expect(screen.queryByText(/the Mac's memory/)).toBeNull();
  });

  it("System on a Linux host: the default GPU worker (openai_compatible, models-capable) says GPU memory", async () => {
    vi.spyOn(api.workers.idle, "get").mockResolvedValue(neverTts());
    const gpu = worker({ id: "gpu", name: "GPU worker (this machine)", kind: "openai_compatible", builtin: false, device: "cuda" });
    const mac = worker({ id: "mac", builtin: true, is_default: false, enabled: false });
    act(() => setStateForTests({ host: host("linux"), workers: [mac, gpu] }));
    render(<WorkerCard />);
    expect(await screen.findByText("· holds about 3.3 GB of GPU memory")).toBeInTheDocument();
    expect(screen.getByText(/needs space on the graphics card/)).toBeInTheDocument();
  });

  it("the built-in worker on a Mac host says the Mac's memory", async () => {
    vi.spyOn(api.workers.idle, "get").mockResolvedValue(neverTts());
    act(() => setStateForTests({ host: host("darwin"), workers: [worker()] }));
    render(<WorkerCard />);
    expect(await screen.findByText("· holds about 3.3 GB of memory")).toBeInTheDocument();
    expect(screen.getByText(/needs space on the Mac's memory/)).toBeInTheDocument();
  });
});

describe("64p · Settings save payload", () => {
  afterEach(() => act(() => setStateForTests({ settings: null, workers: null })));
  it("no longer carries model_idle_unload_min", async () => {
    act(() => setStateForTests({ settings: { ...settings, filler_filter: true }, workers: [worker()] }));
    vi.spyOn(api.workers.idle, "get").mockResolvedValue(LEGACY());
    const save = vi.spyOn(api, "saveSettings").mockImplementation(async (p) => ({ ...settings, ...p }) as never);
    render(<SettingsCard />);
    fireEvent.click(document.getElementById("set-filler")!);
    fireEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0][0]).toEqual({ filler_filter: false });
    expect(save.mock.calls[0][0]).not.toHaveProperty("model_idle_unload_min");
  });
});
