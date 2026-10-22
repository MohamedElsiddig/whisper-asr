import { describe, expect, it, vi } from "vitest";
import { createLiveTap } from "../lib/liveTap";

describe("live tap", () => {
  it("falls back to ScriptProcessor when AudioWorklet.addModule never settles", async () => {
    vi.useFakeTimers();
    const node = () => ({ connect: vi.fn((n) => n), disconnect: vi.fn(), gain: { value: 1 } });
    const sp: any = { ...node(), onaudioprocess: null };
    const ctx: any = {
      sampleRate: 48000,
      destination: node(),
      createGain: vi.fn(node),
      createScriptProcessor: vi.fn(() => sp),
      audioWorklet: { addModule: vi.fn(() => new Promise(() => {})) },
    };
    const src: any = node();
    const p = createLiveTap({ ctx, node: src, channels: 1 }, () => {});
    await vi.advanceTimersByTimeAsync(3100);
    const tap = await p;
    expect(ctx.createScriptProcessor).toHaveBeenCalled();
    expect(src.connect).toHaveBeenCalledWith(sp);
    tap.stop();
    vi.useRealTimers();
  });
});

import { LiveSession } from "../lib/liveSession";
describe("live lag", () => {
  it("keeps measuring between slices (the newest text ages until the next reply)", async () => {
    vi.useFakeTimers();
    let now = 6;
    const fetchFn = vi.fn(async (url: string) =>
      url.endsWith("/sessions")
        ? new Response(JSON.stringify({ session_id: "s1" }), { status: 201 })
        : new Response(JSON.stringify({ segments: [{ start: 0, end: 4, text: "hi", channel: "L", final: true }], language: "en" }), { status: 200 }),
    ) as unknown as typeof fetch;
    const s = new LiveSession({ channels: 1, language: "auto", prompt: "", workerId: null }, () => now, fetchFn);
    await s.start();
    s.send({ t0: 0, channels: [new Float32Array(16000)] });
    await vi.advanceTimersByTimeAsync(0);
    expect(s.state.lagSec).toBe(2); // at the reply: 6 − 4
    for (let i = 0; i < 12; i++) {
      now += 0.5;
      await vi.advanceTimersByTimeAsync(500);
    }
    expect(s.state.lagSec!).toBeGreaterThan(4); // no new text for 6 s: the mean lag grows
    await s.end();
    vi.useRealTimers();
  });
});
