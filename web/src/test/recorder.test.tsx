import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useRecorder } from "../lib/recorder";

/** Minimal MediaRecorder: emits one data chunk and a "stop" event like the browser does. */
class FakeRecorder extends EventTarget {
  static last: FakeRecorder | null = null;
  state: "inactive" | "recording" = "inactive";
  mimeType = "audio/webm";
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  constructor() {
    super();
    FakeRecorder.last = this;
  }
  static isTypeSupported() {
    return true;
  }
  start() {
    this.state = "recording";
  }
  /** what the browser does when the mic track ends, or when stop() is called */
  finish() {
    if (this.state === "inactive") return;
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["abc"], { type: "audio/webm" }) });
    setTimeout(() => this.dispatchEvent(new Event("stop")), 0);
  }
  stop() {
    this.finish();
  }
}

function installFakes() {
  const track = { label: "Fake mic", stop: vi.fn(), getSettings: () => ({ deviceId: "d" }) };
  const stream = { getAudioTracks: () => [track], getTracks: () => [track] };
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: vi.fn().mockResolvedValue(stream), enumerateDevices: vi.fn().mockResolvedValue([]) },
  });
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  class Ctx {
    createAnalyser() {
      return { fftSize: 0, getFloatTimeDomainData: () => {} };
    }
    createMediaStreamSource() {
      return { connect: () => {} };
    }
    close() {
      return Promise.resolve();
    }
  }
  vi.stubGlobal("AudioContext", Ctx);
  vi.stubGlobal("requestAnimationFrame", () => 0);
  vi.stubGlobal("cancelAnimationFrame", () => {});
}

afterEach(() => vi.unstubAllGlobals());

describe("recorder stop (QA 2026-10-21: flaky Record upload)", () => {
  it("still returns the audio when the recorder already stopped by itself (mic track ended)", async () => {
    // P3.4: an unexpected stop no longer waits for the user; the audio goes straight to onUnexpectedEnd (→ upload).
    installFakes();
    const ended = vi.fn();
    const { result } = renderHook(() => useRecorder({ onUnexpectedEnd: ended }));
    await act(async () => {
      await result.current.start();
    });
    expect(result.current.state).toBe("recording");
    await act(async () => {
      FakeRecorder.last!.finish();                       // the track ended before the user pressed Stop
      await new Promise((r) => setTimeout(r, 20));
    });
    expect(ended).toHaveBeenCalledTimes(1);
    expect(ended.mock.calls[0][0].blob.size).toBe(3);
    expect(ended.mock.calls[0][1]).toBe("recording stopped unexpectedly");
    expect(result.current.state).toBe("idle");
    let out: unknown = "unset";
    await act(async () => {
      out = await Promise.race([result.current.stop(), new Promise<"hung">((r) => setTimeout(() => r("hung"), 500))]);
    });
    expect(out).toBeNull(); // nothing left to stop, and it doesn't hang
  });

  it("a double Stop gives exactly one result", async () => {
    installFakes();
    const { result } = renderHook(() => useRecorder());
    await act(async () => {
      await result.current.start();
    });
    let a: unknown, b: unknown;
    await act(async () => {
      [a, b] = await Promise.all([result.current.stop(), result.current.stop()]);
    });
    expect([a, b].filter(Boolean)).toHaveLength(1);
  });
});
