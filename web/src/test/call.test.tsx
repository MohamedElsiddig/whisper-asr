import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { JobDetail } from "../api/types";
import { JobCard } from "../components/JobCard";
import { FullText, SegmentList } from "../components/Transcript";
import { transcriptText, transcriptWithTimestamps } from "../lib/format";
import { callWarning, initialRec, recReducer, supportsCallAudio, useRecorder, type RecEvent, type RecState } from "../lib/recorder";

const run = (evs: RecEvent[], s: RecState = initialRec) => evs.reduce(recReducer, s);

describe("recorder state machine (change 14)", () => {
  it("mic only: idle → mic → recording → idle", () => {
    const s = run([{ t: "start", mode: "mic" }, { t: "mic_ok" }]);
    expect(s).toMatchObject({ phase: "recording", mode: "mic", call: null });
    expect(run([{ t: "stop" }], s).phase).toBe("idle");
  });
  it("call: mic first, then the share step (Step 2), then recording with call audio", () => {
    const pick = run([{ t: "start", mode: "call" }, { t: "mic_ok" }]);
    expect(pick.phase).toBe("picking");
    expect(run([{ t: "pick_ok", audio: true }], pick)).toMatchObject({ phase: "recording", call: "ok" });
  });
  it("no audio track shared → recording continues with the warning; Retry fixes it without stopping", () => {
    let s = run([{ t: "start", mode: "call" }, { t: "mic_ok" }, { t: "pick_ok", audio: false }]);
    expect(s).toMatchObject({ phase: "recording", call: "none" });
    expect(callWarning(s)).toBe(true);
    s = run([{ t: "retry" }], s);
    expect(s).toMatchObject({ phase: "recording", retrying: true });
    s = run([{ t: "pick_ok", audio: true }], s);
    expect(s).toMatchObject({ phase: "recording", call: "ok", retrying: false });
    expect(callWarning(s)).toBe(false);
  });
  it("silence > 4 s and a stopped share both warn; signal returning clears silence only", () => {
    const rec = run([{ t: "start", mode: "call" }, { t: "mic_ok" }, { t: "pick_ok", audio: true }]);
    const silent = run([{ t: "call_silent" }], rec);
    expect(silent.call).toBe("silent");
    expect(run([{ t: "call_signal" }], silent).call).toBe("ok");
    const ended = run([{ t: "call_ended" }], rec);
    expect(ended).toMatchObject({ phase: "recording", call: "ended" });
    expect(run([{ t: "call_signal" }], ended).call).toBe("ended");
  });
  it("cancelling the first share dialog records nothing; cancelling a Retry keeps recording", () => {
    const c = run([{ t: "start", mode: "call" }, { t: "mic_ok" }, { t: "pick_cancel" }]);
    expect(c.phase).toBe("idle");
    expect(c.notice).toMatch(/Share system audio/);
    const r = run([{ t: "start", mode: "call" }, { t: "mic_ok" }, { t: "pick_ok", audio: false }, { t: "retry" }, { t: "pick_cancel" }]);
    expect(r).toMatchObject({ phase: "recording", retrying: false, call: "none" });
  });
  it("mic permission failure ends in error; start is ignored while busy", () => {
    expect(run([{ t: "start", mode: "call" }, { t: "mic_fail", error: "blocked" }])).toMatchObject({ phase: "error", error: "blocked" });
    const busy = run([{ t: "start", mode: "mic" }, { t: "mic_ok" }]);
    expect(run([{ t: "start", mode: "call" }], busy)).toBe(busy);
  });
  it("detects call-audio support (Chromium yes, Safari/Firefox no)", () => {
    const md = { getDisplayMedia: () => {} };
    expect(supportsCallAudio({ mediaDevices: md, userAgent: "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/141.0 Safari/537.36" } as unknown as Navigator)).toBe(true);
    expect(supportsCallAudio({ mediaDevices: md, userAgent: "Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15 Version/18.0 Safari/605.1.15" } as unknown as Navigator)).toBe(false);
    expect(supportsCallAudio({ mediaDevices: md, userAgent: "Mozilla/5.0 (Macintosh) Gecko/20100101 Firefox/140.0" } as unknown as Navigator)).toBe(false);
    expect(supportsCallAudio({ mediaDevices: {}, userAgent: "Chrome/141" } as unknown as Navigator)).toBe(false);
  });
});

describe("call mode hook with faked media", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("merges mic → L and system → R, drops the video track, and returns channels=2", async () => {
    const node = () => ({ connect: vi.fn(function (this: unknown, n: unknown) { return n; }), disconnect: vi.fn(), gain: { value: 1 } });
    const merger = { ...node(), connect: vi.fn() };
    const micSrc = { connect: vi.fn((n: unknown) => n) };
    const sysSrc = { connect: vi.fn((n: unknown) => n), disconnect: vi.fn() };
    let srcCall = 0;
    class Ctx {
      createAnalyser() { return { fftSize: 0, getFloatTimeDomainData: () => {} }; }
      createMediaStreamSource() { return srcCall++ === 0 ? micSrc : sysSrc; }
      createChannelMerger(n: number) { expect(n).toBe(2); return merger; }
      createGain() { return node(); }
      createMediaStreamDestination() { return { channelCount: 0, stream: { id: "stereo" } }; }
      close() { return Promise.resolve(); }
    }
    class Rec extends EventTarget {
      state = "inactive"; mimeType = "audio/webm;codecs=opus"; ondataavailable: ((e: { data: Blob }) => void) | null = null; stream: unknown;
      constructor(s: unknown) { super(); this.stream = s; }
      static isTypeSupported() { return true; }
      start() { this.state = "recording"; }
      stop() { this.state = "inactive"; this.ondataavailable?.({ data: new Blob(["ab"]) }); setTimeout(() => this.dispatchEvent(new Event("stop")), 0); }
    }
    const micTrack = { label: "Mic", stop: vi.fn(), getSettings: () => ({ deviceId: "m" }) };
    const video = { stop: vi.fn() };
    const sysAudio = { stop: vi.fn(), addEventListener: vi.fn() };
    const ds = { getVideoTracks: () => [video], getAudioTracks: () => [sysAudio], getTracks: () => [sysAudio], removeTrack: vi.fn() };
    const gum = vi.fn().mockResolvedValue({ getAudioTracks: () => [micTrack], getTracks: () => [micTrack] });
    const gdm = vi.fn().mockResolvedValue(ds);
    Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: gum, getDisplayMedia: gdm, enumerateDevices: vi.fn().mockResolvedValue([]) } });
    vi.stubGlobal("MediaStream", class { constructor(public tracks: unknown[]) {} });
    vi.stubGlobal("MediaRecorder", Rec);
    vi.stubGlobal("AudioContext", Ctx);
    vi.stubGlobal("requestAnimationFrame", () => 0);
    vi.stubGlobal("cancelAnimationFrame", () => {});
    const { result } = renderHook(() => useRecorder());
    await act(async () => {
      await result.current.start("call");
    });
    expect(gum).toHaveBeenCalledWith({ audio: { echoCancellation: true, noiseSuppression: true } });
    expect(gdm).toHaveBeenCalledWith(expect.objectContaining({ video: true, audio: true, systemAudio: "include" }));
    expect(video.stop).toHaveBeenCalled();
    expect(result.current.st).toMatchObject({ phase: "recording", mode: "call", call: "ok" });
    let out: Awaited<ReturnType<typeof result.current.stop>> = null;
    await act(async () => {
      out = await result.current.stop();
    });
    expect(out!.channels).toBe(2);
    expect(result.current.st.phase).toBe("idle");
  });
});

const segs = [
  { idx: 0, start: 0, end: 3, text: "hello", speaker: "you" as const },
  { idx: 1, start: 3.5, end: 6, text: "hi there", speaker: "others" as const },
  { idx: 2, start: 6.2, end: 8, text: "and more", speaker: "others" as const },
];
describe("speakers (change 14)", () => {
  it("copies with speakers", () => {
    expect(transcriptWithTimestamps(segs)).toBe("[00:00] You: hello\n[00:03] Others: hi there\n[00:06] Others: and more");
    expect(transcriptText(segs)).toBe("You: hello\nOthers: hi there\nand more");
  });
  it("shows a chip per segment in Timestamps and at speaker changes in Full text", () => {
    const { container, unmount } = render(<SegmentList segments={segs} active={-1} language="en" canSeek />);
    expect(container.querySelectorAll("li.two")).toHaveLength(3);
    expect(container.querySelectorAll(".spk.you")).toHaveLength(1);
    unmount();
    const ft = render(<FullText segments={segs} active={-1} language="en" canSeek />);
    expect(ft.container.querySelectorAll(".spk")).toHaveLength(2);
    expect(ft.container.querySelectorAll("p")).toHaveLength(2);
  });
});

describe("Upload another (change 16)", () => {
  it("is the primary action and its menu offers Record and Record call", () => {
    act(() => setStateForTests({ providers: [] }));
    const onNew = vi.fn();
    const job = { id: "j", status: "done", filename: "a.ogg", audio_sec: 2, audio_available: true, segment_count: 1, created_at: new Date().toISOString(), segments: [{ idx: 0, start: 0, end: 1, text: "x" }], documents: { status: "none", error: null, files: [] } } as unknown as JobDetail;
    render(<JobCard job={job} onNew={onNew} />);
    expect(screen.queryByRole("button", { name: "New" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Upload another/ }));
    expect(onNew).toHaveBeenLastCalledWith("file");
    fireEvent.click(screen.getByRole("button", { name: "Record instead" }));
    fireEvent.click(screen.getByRole("menuitem", { name: /^Record\s*mic only/ }));
    expect(onNew).toHaveBeenLastCalledWith("record");
    fireEvent.click(screen.getByRole("button", { name: "Record instead" }));
    expect(screen.getByRole("menuitem", { name: /Record call/ })).toBeInTheDocument();
  });
});
