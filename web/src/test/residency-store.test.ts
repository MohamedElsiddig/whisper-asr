/**
 * 26 Oct 2026 (owner: "state must update live, no page refresh"): the resident model is not in the 10 s health
 * SSE tick alone. These pin the store side of it:
 *   - a residency beat reads `/api/health` + `/api/textmodel` at once and once a second, then stops by itself;
 *   - a forced read is never answered by a read that started before the action (the "pill still shows the model
 *     I just unloaded" race);
 *   - a job starting / finishing makes the store follow the worker's swap (Whisper ↔ the clean-up model).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import {
  applyJobEvent,
  getState,
  loadBuiltinText,
  pollResidency,
  stopResidencyPoll,
  setStateForTests,
  RESIDENCY_POLL_MS,
} from "../api/store";
import type { Job } from "../api/types";

const worker = (loaded: string | null) => ({
  status: "healthy",
  error: null,
  worker: {
    online: true, device: "cuda", runtime: "cuda", model: "large-v3-turbo",
    loaded_model: loaded, model_loaded: !!loaded, model_present: true,
  },
}) as never;

const builtin = (loaded: string | null) => ({
  builtin: { available: true, band: "swap", loaded, models: [{ id: "text-qwen2.5-3b-q4", key: "3b", label: "qwen2.5-3b-instruct" }] },
}) as never;

const job = (status: string) => ({ id: "j1", status, created_at: "2026-10-26T12:00:00Z" }) as unknown as Job;

const stub = () => {
  const health = vi.spyOn(api, "health").mockResolvedValue(worker("large-v3-turbo"));
  const text = vi.spyOn(api, "textModel").mockResolvedValue(builtin(null));
  const workers = vi.spyOn(api, "workers").mockResolvedValue({ workers: [], routing: { fallback: "next_ready" } } as never);
  return { health, text, workers };
};

beforeEach(() => {
  setStateForTests({ health: null, builtinText: null, workers: null, workersError: null });
});

afterEach(() => {
  stopResidencyPoll();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("26 Oct: residency follows the worker, without a reload", () => {
  it("reads health + text model at once, then once a second, and stops when the window ends", async () => {
    vi.useFakeTimers();
    const { health, text } = stub();
    pollResidency(3000);
    await vi.advanceTimersByTimeAsync(0);
    expect(health).toHaveBeenCalledTimes(1);
    expect(text).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(RESIDENCY_POLL_MS);
    expect(health).toHaveBeenCalledTimes(2);

    await vi.advanceTimersByTimeAsync(4000); // past the 3 s window: the beat must be over
    const reads = health.mock.calls.length;
    expect(reads).toBeGreaterThanOrEqual(3);
    await vi.advanceTimersByTimeAsync(5000);
    expect(health.mock.calls.length).toBe(reads); // idle app: no polling, no requests
  });

  it("a second action extends the window instead of starting a second loop", async () => {
    vi.useFakeTimers();
    const { health } = stub();
    pollResidency(2000);
    await vi.advanceTimersByTimeAsync(0);
    expect(health).toHaveBeenCalledTimes(1);

    pollResidency(2000); // a second click while the first is still settling
    await vi.advanceTimersByTimeAsync(RESIDENCY_POLL_MS);
    // One loop, one read per second — never two.
    expect(health).toHaveBeenCalledTimes(2);

    await vi.advanceTimersByTimeAsync(3000);
    const reads = health.mock.calls.length;
    await vi.advanceTimersByTimeAsync(5000);
    expect(health.mock.calls.length).toBe(reads);
  });

  it("an Unload-style forced read is not answered by a read that started before it", async () => {
    const stale = vi.spyOn(api, "textModel");
    let answerStale!: (v: unknown) => void;
    stale.mockImplementationOnce(() => new Promise((r) => { answerStale = r; }) as never);
    // The 10 s tick's read is in flight…
    const before = loadBuiltinText(true);
    await Promise.resolve();
    await Promise.resolve();
    expect(typeof answerStale).toBe("function");
    // …and the owner clicks Unload: its read must come after, not join the one already on the wire.
    const after = loadBuiltinText(true);
    stale.mockResolvedValue(builtin(null));
    answerStale(builtin("text-qwen2.5-3b-q4")); // the stale answer arrives last
    await before;
    await after;
    // Two reads: the tick's (dropped) and the action's own — joining the first would answer the click with the
    // state from before it.
    expect(stale).toHaveBeenCalledTimes(2);
    expect(getState().builtinText?.loaded ?? null).toBeNull();
  });

  it("a transcription starting swaps the pill's facts: Whisper resident, the clean-up model gone", async () => {
    vi.useFakeTimers();
    // The clean-up model is on the card right now…
    setStateForTests({ builtinText: { loaded: "text-qwen2.5-3b-q4" } as never });
    // …and the worker is loading Whisper for a job.
    const { health, text } = stub();
    act(() => applyJobEvent(job("running")));
    await vi.advanceTimersByTimeAsync(0);
    expect(health).toHaveBeenCalled();
    expect(text).toHaveBeenCalled();
    expect(getState().health?.worker.loaded_model).toBe("large-v3-turbo");
    expect(getState().builtinText?.loaded ?? null).toBeNull();
  });

  it("a job finishing is followed too — the worker's own idle unload shows up", async () => {
    vi.useFakeTimers();
    const { health } = stub();
    health.mockResolvedValue(worker(null)); // nothing resident any more
    act(() => applyJobEvent(job("done")));
    await vi.advanceTimersByTimeAsync(0);
    expect(getState().health?.worker.loaded_model).toBeNull();
  });

  it("an ordinary job event does not start a beat (no polling while idle)", async () => {
    vi.useFakeTimers();
    const { health } = stub();
    act(() => applyJobEvent(job("queued")));
    await vi.advanceTimersByTimeAsync(0);
    expect(health).not.toHaveBeenCalled();
  });
});

// `act` is only needed for React state; the store is plain JS, so a no-op keeps the calls readable.
function act(fn: () => void) {
  fn();
}
