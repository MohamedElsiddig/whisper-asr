import { describe, expect, it } from "vitest";

import type { Job } from "../api/types";
import { liveSpeed } from "../components/SpeedChart";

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
