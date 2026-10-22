import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { JobDetail } from "../api/types";
import { JobCard } from "../components/JobCard";
import { MicPicker } from "../components/MicPicker";
import { cleanMicLabel, micOptions, QUIET_CALL_MS, QUIET_MIC_MS, QuietWatch, readMicId, resolveMic, saveMic } from "../lib/mics";
import { useRecorder } from "../lib/recorder";
import { RecorderProvider } from "../lib/RecorderContext";

const DEVS = [
  { kind: "audioinput", deviceId: "default", label: "Default - MacBook Pro Microphone (Built-in)", groupId: "g1" },
  { kind: "audioinput", deviceId: "mbp", label: "MacBook Pro Microphone (Built-in)", groupId: "g1" },
  { kind: "audioinput", deviceId: "air", label: "AirPods Pro", groupId: "g2" },
  { kind: "audioinput", deviceId: "usb", label: "USB Headset (0d8c:0014)", groupId: "g3" },
  { kind: "audiooutput", deviceId: "spk", label: "Speakers", groupId: "g1" },
] as MediaDeviceInfo[];

beforeEach(() => localStorage.clear());
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("microphone list (27b)", () => {
  it("shows the system default once, then the other inputs, with clean names", () => {
    const o = micOptions(DEVS);
    expect(o.map((x) => [x.id, x.label, x.isDefault])).toEqual([
      [null, "MacBook Pro Microphone", true],
      ["air", "AirPods Pro", false],
      ["usb", "USB Headset", false],
    ]);
    expect(cleanMicLabel("Communications - Headset (046d:0a8f)")).toBe("Headset");
  });
  it("without a 'default' entry the first input is the default", () => {
    const o = micOptions(DEVS.filter((d) => d.deviceId !== "default"));
    expect(o[0]).toMatchObject({ id: null, deviceId: "mbp", isDefault: true });
    expect(o).toHaveLength(3);
  });
  it("falls back to the default when the saved device is gone", () => {
    const o = micOptions(DEVS);
    expect(resolveMic("air", o)?.label).toBe("AirPods Pro");
    expect(resolveMic("gone", o)?.isDefault).toBe(true);
    expect(resolveMic(null, o)?.isDefault).toBe(true);
  });
  it("remembers the choice, and survives a broken localStorage", () => {
    saveMic("air", "AirPods Pro");
    expect(readMicId()).toBe("air");
    saveMic(null, null);
    expect(readMicId()).toBeNull();
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("denied");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("denied");
    });
    expect(() => saveMic("x", "X")).not.toThrow();
    expect(readMicId()).toBeNull();
  });
});

describe("quiet-mic watch (27b)", () => {
  const feed = (w: QuietWatch, ms: number, db: number | null, others: boolean | null, t0: number) => {
    let t = t0;
    for (; t < t0 + ms; t += 100) w.push(t, db, others);
    return t;
  };
  it("call: warns after ~20 s below -50 dBFS while Others has audio; clears when the level recovers", () => {
    const w = new QuietWatch();
    let t = feed(w, QUIET_CALL_MS - 1000, -62, true, 1);
    expect(w.quiet).toBe(false);
    t = feed(w, 1500, -62, true, t);
    expect(w.quiet).toBe(true);
    t = feed(w, 400, -30, true, t);
    expect(w.quiet).toBe(false);
  });
  it("call: no warning while Others is silent too", () => {
    const w = new QuietWatch();
    feed(w, QUIET_CALL_MS * 2, -70, false, 1);
    expect(w.quiet).toBe(false);
  });
  it("mic only: ~30 s of near silence; muted never warns", () => {
    const w = new QuietWatch();
    let t = feed(w, QUIET_CALL_MS + 1000, null, null, 1);
    expect(w.quiet).toBe(false);
    feed(w, QUIET_MIC_MS - QUIET_CALL_MS, null, null, t);
    expect(w.quiet).toBe(true);
    const m = new QuietWatch();
    for (t = 1; t < 40_000; t += 100) m.push(t, null, null, true);
    expect(m.quiet).toBe(false);
  });
  it("speech in between resets the count", () => {
    const w = new QuietWatch();
    let t = feed(w, 15_000, -60, true, 1);
    t = feed(w, 500, -20, true, t);
    feed(w, 15_000, -60, true, t);
    expect(w.quiet).toBe(false);
  });
});

function fakeMedia(gum = vi.fn().mockResolvedValue({ getTracks: () => [{ stop: vi.fn() }], getAudioTracks: () => [] })) {
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: gum, enumerateDevices: vi.fn().mockResolvedValue(DEVS), addEventListener: vi.fn(), removeEventListener: vi.fn() },
  });
  return gum;
}

describe("Microphone picker (27b)", () => {
  it("lists the inputs with ✓, remembers the pick, and says when it applies", async () => {
    fakeMedia();
    act(() => setStateForTests({ settings: null }));
    render(<RecorderProvider><MicPicker variant="select" /></RecorderProvider>);
    const btn = await screen.findByRole("button", { name: /MacBook Pro Microphone \(default\)/ });
    fireEvent.click(btn);
    const box = await screen.findByRole("listbox", { name: "Microphone" });
    expect(box).toHaveTextContent("Matches your system input by default · remembered");
    const opts = await screen.findAllByRole("option");
    expect(opts).toHaveLength(3);
    expect(opts[0]).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("option", { name: /AirPods Pro/ }));
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(screen.getByRole("button", { name: /AirPods Pro/ })).toBeInTheDocument();
    expect(localStorage.getItem("micDevice")).toBe("air");
  });
  it("keyboard: arrows move, Enter picks, Escape closes", async () => {
    fakeMedia();
    render(<RecorderProvider><MicPicker variant="select" /></RecorderProvider>);
    fireEvent.click(await screen.findByRole("button", { name: /MacBook Pro/ }));
    await screen.findAllByRole("option");
    await waitFor(() => expect(document.activeElement).toHaveAttribute("aria-selected", "true"));
    fireEvent.keyDown(screen.getByRole("listbox"), { key: "ArrowDown" });
    fireEvent.keyDown(screen.getByRole("listbox"), { key: "ArrowDown" });
    fireEvent.keyDown(screen.getByRole("listbox"), { key: "Enter" });
    expect(localStorage.getItem("micDevice")).toBe("usb");
    fireEvent.click(screen.getByRole("button", { name: /USB Headset/ }));
    await screen.findByRole("listbox");
    fireEvent.keyDown(screen.getByRole("listbox"), { key: "Escape" });
    expect(screen.queryByRole("listbox")).toBeNull();
  });
});

describe("recorder uses the chosen mic (27b)", () => {
  function stubAudio() {
    class Ctx {
      createAnalyser() { return { fftSize: 0, getFloatTimeDomainData: () => {}, connect: vi.fn() }; }
      createMediaStreamSource() { return { connect: vi.fn((n: unknown) => n) }; }
      close() { return Promise.resolve(); }
    }
    class Rec extends EventTarget {
      state = "inactive"; mimeType = "audio/webm"; ondataavailable: unknown = null;
      static isTypeSupported() { return true; }
      start() { this.state = "recording"; }
      stop() { this.state = "inactive"; this.dispatchEvent(new Event("stop")); }
    }
    vi.stubGlobal("MediaRecorder", Rec);
    vi.stubGlobal("AudioContext", Ctx);
    vi.stubGlobal("requestAnimationFrame", () => 0);
    vi.stubGlobal("cancelAnimationFrame", () => {});
  }
  const track = { label: "AirPods Pro", stop: vi.fn(), getSettings: () => ({ deviceId: "air" }), addEventListener: vi.fn() };
  const stream = { getAudioTracks: () => [track], getTracks: () => [track] };

  it("passes the deviceId (mic and call modes)", async () => {
    stubAudio();
    const gum = fakeMedia(vi.fn().mockResolvedValue(stream));
    const { result } = renderHook(() => useRecorder());
    await act(async () => {
      await result.current.start("mic", "air");
    });
    expect(gum).toHaveBeenCalledWith({ audio: { deviceId: { exact: "air" } } });
    expect(result.current.micName).toBe("AirPods Pro");
    await act(async () => {
      result.current.discard();
    });
    gum.mockClear();
    Object.assign(navigator.mediaDevices, { getDisplayMedia: vi.fn().mockRejectedValue(Object.assign(new Error("x"), { name: "NotAllowedError" })) });
    await act(async () => {
      await result.current.start("call", "air");
    });
    expect(gum).toHaveBeenCalledWith({ audio: { echoCancellation: true, noiseSuppression: true, deviceId: { exact: "air" } } });
  });

  it("falls back to the default when the saved mic is gone", async () => {
    stubAudio();
    const gum = fakeMedia(vi.fn().mockRejectedValueOnce(Object.assign(new Error("gone"), { name: "OverconstrainedError" })).mockResolvedValue(stream));
    const { result } = renderHook(() => useRecorder());
    await act(async () => {
      await result.current.start("mic", "gone");
    });
    expect(gum).toHaveBeenNthCalledWith(2, { audio: true });
    expect(result.current.st.phase).toBe("recording");
  });
});

const nomicJob = {
  id: "jn", status: "done", filename: "call.webm", audio_sec: 20, audio_available: false, channels: 2, segment_count: 1, created_at: new Date().toISOString(),
  segments: [{ idx: 1, start: 4, end: 8, text: "مرحبا", speaker: "others" }], documents: { status: "none", error: null, files: [] },
  mic_note: "no_speech", hidden_count: { you: 2, others: 0 },
} as unknown as JobDetail;

describe("no speech on the mic (27b)", () => {
  it("says so in the meta and the transcript; show fetches the hidden lines with include_filtered", async () => {
    act(() => setStateForTests({ providers: [] }));
    const full = { ...nomicJob, segments: [
      { idx: 0, start: 0, end: 2, text: "Thank you.", speaker: "you", filtered: true, filter_reason: "filler" },
      ...nomicJob.segments,
      { idx: 2, start: 10, end: 12, text: "...", speaker: "you", filtered: true, filter_reason: "silent" },
    ] } as JobDetail;
    const spy = vi.spyOn(api, "job").mockResolvedValue(full);
    const { container } = render(<JobCard job={nomicJob} onNew={() => {}} />);
    expect(container.querySelector(".fname small")).toHaveTextContent("· No speech detected on your mic");
    const notice = container.querySelector("li.nomic")!;
    expect(notice).toHaveTextContent("No speech detected on your mic · Hidden lines: 2 (show)");
    fireEvent.click(screen.getByRole("button", { name: "(show)" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("jn", true));
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(2));
    expect(screen.getByText("hidden · filler")).toBeInTheDocument();
    expect(screen.getByText("hidden · not speech")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "(hide)" }));
    expect(container.querySelectorAll("li.hid")).toHaveLength(0);
    // Full text starts with the same notice
    fireEvent.click(screen.getByRole("button", { name: "Full text" }));
    expect(container.querySelector(".ftext .nomicp")).toHaveTextContent("No speech detected on your mic");
  });
  it("jobs without the note look as before", () => {
    act(() => setStateForTests({ providers: [] }));
    const { container } = render(<JobCard job={{ ...nomicJob, mic_note: null }} onNew={() => {}} />);
    expect(container.querySelector(".nomic, .nomicp, .nomicm")).toBeNull();
  });
});
