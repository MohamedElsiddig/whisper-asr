import { act, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Job, Stats } from "../api/types";
import { setStateForTests } from "../api/store";
import { LIVE_TICK_MS, SpeedChart, liveSpeed } from "../components/SpeedChart";

const job = (patch: Partial<Job> = {}) =>
  ({
    id: "j1",
    status: "running",
    audio_sec: 120,
    progress: 0.5,
    started_at: "2026-10-24T10:00:00.000Z",
    ...patch,
  }) as Job;

const now = Date.parse("2026-10-24T10:00:30.000Z"); // 30 s elapsed

describe("liveSpeed", () => {
  it("is audio covered so far ÷ elapsed (same ×realtime unit as finished jobs)", () => {
    // 0.5 × 120 s = 60 s processed in 30 s → 2× realtime
    expect(liveSpeed(job(), now)).toBe(2);
  });

  it("is null before any progress, without an audio duration or a start time", () => {
    expect(liveSpeed(job({ progress: 0 }), now)).toBeNull();
    expect(liveSpeed(job({ audio_sec: null }), now)).toBeNull();
    expect(liveSpeed(job({ started_at: null }), now)).toBeNull();
  });

  it("is null for a finished job and for an unusable clock", () => {
    expect(liveSpeed(job({ status: "done" }), now)).toBeNull();
    expect(liveSpeed(job(), Date.parse("2026-10-24T10:00:00.100Z"))).toBeNull();
    expect(liveSpeed(undefined, now)).toBeNull();
  });
});

// ---------------------------------------------------------------------------------------------------------
// The chart's live current-job tick (owner, 27 Oct 2026): 500 ms, like the worker dashboard, and paused
// while the tab is hidden. The finished-jobs series is untouched — this interval never fetches.
// ---------------------------------------------------------------------------------------------------------

const STATS: Stats = {
  today: { audio_sec: 600, jobs: 2, failed: 0 },
  throughput: { median_speed_x: 20, window_jobs: 1 },
  speed_series: [{ t: "2026-10-24T09:59:00.000Z", speed_x: 20 }],
};

const STARTED = Date.parse("2026-10-24T10:00:00.000Z");
/** 10 s in, half of a 120 s recording → exactly 6.0× live. */
const RUNNING = job({ started_at: new Date(STARTED).toISOString(), progress: 0.5, audio_sec: 120 });

const legend = () => document.querySelector(".legend")!.textContent!;

/** jsdom's `document.hidden` is a read-only getter; the tests own it for the duration of a case. */
function setHidden(hidden: boolean) {
  Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
}

function mount(jobs: Job[] = [RUNNING]) {
  act(() => setStateForTests({ jobs, stats: STATS, jobsLoaded: true }));
  return render(<SpeedChart />);
}

afterEach(() => {
  setHidden(false);
  act(() => setStateForTests({ jobs: [], stats: null, jobsLoaded: false }));
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("SpeedChart: the live rate ticks every 500 ms (owner, 27 Oct 2026)", () => {
  it("re-reads the current job's clock at 500 ms — not 1000", () => {
    vi.useFakeTimers();
    vi.setSystemTime(STARTED + 10_000);
    const every = vi.spyOn(window, "setInterval");
    mount();

    // the interval that drives the live number is 500 ms
    expect(LIVE_TICK_MS).toBe(500);
    expect(every.mock.calls.map(([, ms]) => ms)).toContain(500);
    expect(legend()).toContain("6.0× live");

    // 499 ms: no tick yet, so the number on screen is still the 10 s one
    act(() => {
      vi.advanceTimersByTime(499);
    });
    expect(legend()).toContain("6.0× live");

    // one more millisecond: the 500 ms tick lands and the rate is recomputed (60 s / 10.5 s = 5.7×)
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(legend()).toContain("5.7× live");
    expect(legend()).not.toContain("6.0×");

    every.mockRestore();
  });

  it("does not tick when no job runs (and the finished series is left alone)", () => {
    vi.useFakeTimers();
    vi.setSystemTime(STARTED + 60_000);
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const every = vi.spyOn(window, "setInterval");
    mount([]);

    expect(every.mock.calls.map(([, ms]) => ms)).not.toContain(LIVE_TICK_MS);
    act(() => {
      vi.advanceTimersByTime(5_000);
    });
    // idle: the legend keeps the finished-jobs copy and nothing was fetched by a tick
    expect(legend()).toContain("20.0× latest");
    expect(fetchSpy).not.toHaveBeenCalled();
    every.mockRestore();
  });

  it("pauses while the tab is hidden and is current again the moment it returns", () => {
    vi.useFakeTimers();
    vi.setSystemTime(STARTED + 10_000);
    mount();
    expect(legend()).toContain("6.0× live");

    // hidden: the interval stops, so time passing changes nothing on screen
    act(() => {
      setHidden(true);
      document.dispatchEvent(new Event("visibilitychange"));
    });
    act(() => {
      vi.advanceTimersByTime(5_000);
    });
    expect(legend()).toContain("6.0× live");

    // visible again: the first render re-reads the clock at once (15 s elapsed → 4.0×), not one tick late
    act(() => {
      setHidden(false);
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(legend()).toContain("4.0× live");

    // …and the 500 ms tick resumes from there (15.5 s → 3.9×)
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(legend()).toContain("3.9× live");
  });

  it("keeps the finished series and its copy as they were (the tick is a re-render, not a request)", () => {
    vi.useFakeTimers();
    vi.setSystemTime(STARTED + 10_000);
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    mount();
    act(() => {
      vi.advanceTimersByTime(2_000);
    });
    // the series line still describes the same finished jobs; the live figure is the only thing moving
    const chart = document.querySelector(".chart svg")!;
    expect(chart).toHaveAttribute("aria-label", "Processing speed of the last 1 job, latest 20.0× realtime");
    expect(legend()).toContain("peak 20.0× · last 1 finished job");
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
