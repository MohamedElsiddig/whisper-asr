import "fake-indexeddb/auto";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CLIENT_ID } from "../api/client";

vi.mock("../lib/upload", () => ({ startUpload: vi.fn(async () => ({ id: "job-live" })), useUpload: () => null }));
// The tap is the only browser-audio piece; tests feed it 16 kHz blocks directly.
const tap = vi.hoisted(() => ({ onBlock: null as null | ((b: Float32Array[], rate: number) => void), stopped: 0 }));
vi.mock("../lib/liveTap", () => ({
  createLiveTap: vi.fn(async (_g: unknown, onBlock: (b: Float32Array[], rate: number) => void) => {
    tap.onBlock = onBlock;
    return { stop: () => { tap.stopped++; tap.onBlock = null; } };
  }),
}));
import { startUpload } from "../lib/upload";
import { LivePanel, LiveSwitch, LatencySeg, MarkButton, MarksStrip } from "../components/Live";
import { GlobalRecordingBar } from "../components/RecordingBar";
import { LiveSession } from "../lib/liveSession";
import { LiveWindower, mergeLive, resampleTo16k, STEP_SEC, type LiveSeg } from "../lib/liveWindow";
import { RecorderProvider, useRecorderCtx } from "../lib/RecorderContext";
import type { Page } from "../lib/router";

const SR = 16000;
const block = (sec: number, nch: 1 | 2 = 1) => Array.from({ length: nch }, () => new Float32Array(Math.round(sec * SR)));

describe("live windowing (P3.5 + 23a)", () => {
  it("emits step + 2 s overlap windows with absolute t0, and a latency change applies from the next slice", () => {
    let step = STEP_SEC.balanced;
    const w = new LiveWindower(2, () => step);
    const out = [];
    for (let i = 0; i < 32; i++) {
      // 8 s of audio in 0.25 s blocks
      const r = w.push(block(0.25, 2));
      if (r) out.push(r);
    }
    expect(out.map((x) => [x.t0, x.channels[0].length / SR])).toEqual([[0, 4], [2, 6]]); // first window has no history yet
    expect(out[0].channels).toHaveLength(2);
    step = STEP_SEC.faster; // owner switches to Faster mid-recording
    const next = [];
    for (let i = 0; i < 20; i++) {
      const r = w.push(block(0.25, 2));
      if (r) next.push(r);
    }
    expect(next.map((x) => [x.t0, x.channels[0].length / SR])).toEqual([[6, 4.5], [8.5, 4.5]]); // 2.5 s step + 2 s overlap
  });
  it("resamples 48 kHz to 16 kHz", () => {
    expect(resampleTo16k(new Float32Array(48000).fill(0.5), 48000).length).toBe(16000);
    expect(resampleTo16k(new Float32Array(48000).fill(0.5), 48000)[100]).toBeCloseTo(0.5);
  });
  it("de-duplicates overlapping windows and keeps one 'listening…' line per speaker", () => {
    const a: LiveSeg[] = [{ start: 0, end: 2.8, text: "hello", speaker: "you", final: true }, { start: 3, end: 4, text: "and th", speaker: "you", final: false }];
    const b: LiveSeg[] = [{ start: 0.1, end: 2.9, text: "hello", speaker: "you", final: true }, { start: 3, end: 5.8, text: "and then", speaker: "you", final: true }, { start: 6, end: 7, text: "we", speaker: "you", final: false }];
    const lines = mergeLive(mergeLive([], a), b);
    expect(lines.map((l) => [l.text, l.final])).toEqual([["hello", true], ["and then", true], ["we", false]]);
    // the other speaker's lines are independent
    const c = mergeLive(lines, [{ start: 1.5, end: 4, text: "yes", speaker: "others", final: true }]);
    expect(c.filter((l) => l.speaker === "others")).toHaveLength(1);
    expect(c.filter((l) => !l.final)).toHaveLength(1);
  });
});

function fakeFetch(handler: (url: string, init?: RequestInit) => { status: number; body?: unknown }) {
  return vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const r = handler(String(url), init);
    return new Response(r.body === undefined ? null : JSON.stringify(r.body), { status: r.status, headers: { "Content-Type": "application/json" } });
  });
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 15)); });

describe("live session lifecycle", () => {
  it("create → per-channel audio with t0 → delete", async () => {
    const f = fakeFetch((u, i) => {
      if (u === "/api/live/sessions") return { status: 201, body: { session_id: "S1" } };
      if (u.includes("/audio")) return { status: 200, body: { segments: [{ start: 0, end: 2, text: u.includes("channel=R") ? "hi" : "hello", speaker: u.includes("channel=R") ? "others" : "you", final: true }], language: "en" } };
      if (i?.method === "DELETE") return { status: 204 };
      return { status: 404 };
    });
    const s = new LiveSession({ channels: 2, language: "auto", prompt: "", workerId: "w1" }, () => 6, f as unknown as typeof fetch);
    await s.start();
    expect(JSON.parse(String(f.mock.calls[0][1]!.body))).toEqual({ channels: 2, language: "auto", prompt: "", worker_id: "w1" });
    s.send({ t0: 2, channels: [new Float32Array(SR * 4), new Float32Array(SR * 4)] });
    await flush();
    const urls = f.mock.calls.map((c) => String(c[0]));
    expect(urls).toContain("/api/live/sessions/S1/audio?channel=L&t0=2.000");
    expect(urls).toContain("/api/live/sessions/S1/audio?channel=R&t0=2.000");
    expect((f.mock.calls[1][1]!.body as ArrayBuffer).byteLength).toBe(SR * 4 * 4); // raw f32le
    expect(s.state).toMatchObject({ status: "live", language: "en", lagSec: 4 });
    expect(s.state.lines.map((l) => l.text).sort()).toEqual(["hello", "hi"]);
    await s.end();
    expect(f.mock.calls.at(-1)).toEqual(["/api/live/sessions/S1", { method: "DELETE", headers: { "X-Client-Id": CLIENT_ID } }]); // #69 S4
  });
  it("409 busy pauses (recording unaffected) and retries on the next window; 503 shows offline", async () => {
    let busy = true;
    const f = fakeFetch((u) => {
      if (u === "/api/live/sessions") return busy ? { status: 409, body: { reason: "busy" } } : { status: 201, body: { session_id: "S2" } };
      if (u.includes("/audio")) return { status: 200, body: { segments: [], language: null } };
      return { status: 204 };
    });
    const s = new LiveSession({ channels: 1, language: "ar", prompt: "", workerId: null }, () => 4, f as unknown as typeof fetch);
    await s.start();
    expect(s.state).toMatchObject({ status: "paused", reason: "Live is paused while another job transcribes; recording continues." });
    s.send({ t0: 0, channels: [new Float32Array(SR)] });
    await flush();
    expect(s.state.status).toBe("paused");
    busy = false; // the worker frees up
    s.send({ t0: 4, channels: [new Float32Array(SR)] });
    await flush();
    expect(s.state.status).toBe("live");
    const off = new LiveSession({ channels: 1, language: "ar", prompt: "", workerId: null }, () => 0, fakeFetch(() => ({ status: 503 })) as unknown as typeof fetch);
    await off.start();
    expect(off.state.status).toBe("offline");
  });
});

// ---------------------------------------------------------------- provider (recorder fakes)
class FakeRecorder extends EventTarget {
  static last: FakeRecorder | null = null;
  state: "inactive" | "recording" = "inactive";
  mimeType = "audio/webm;codecs=opus";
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
  stop() {
    if (this.state === "inactive") return;
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["Z"]) });
    setTimeout(() => this.dispatchEvent(new Event("stop")), 0);
  }
}
let now = 0;
function installMedia() {
  const mic = { label: "mic", stop: vi.fn(), getSettings: () => ({ deviceId: "m" }), addEventListener: vi.fn() };
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: vi.fn().mockResolvedValue({ getAudioTracks: () => [mic], getTracks: () => [mic] }), enumerateDevices: vi.fn().mockResolvedValue([]) },
  });
  class Ctx {
    sampleRate = SR;
    createAnalyser() {
      return { fftSize: 0, getFloatTimeDomainData: () => {} };
    }
    createMediaStreamSource() {
      return { connect: vi.fn() };
    }
    close() {
      return Promise.resolve();
    }
  }
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  vi.stubGlobal("AudioContext", Ctx);
  vi.stubGlobal("requestAnimationFrame", () => 0);
  vi.stubGlobal("cancelAnimationFrame", () => {});
  now = 1000;
  vi.spyOn(performance, "now").mockImplementation(() => now);
}

function Controls() {
  const c = useRecorderCtx();
  return (
    <div>
      <LiveSwitch />
      <LatencySeg />
      <button onClick={() => c.start("mic", { language: "auto", prompt: "", workerId: null })}>rec</button>
      <button onClick={() => void c.stopAndUpload()}>stop</button>
      <input aria-label="names" />
      <MarkButton />
      <LivePanel />
      <MarksStrip />
    </div>
  );
}
function Harness() {
  const [page, setPage] = useState<Page>("transcribe");
  return (
    <RecorderProvider confirmFn={() => true}>
      {(["transcribe", "history", "system"] as Page[]).map((p) => (
        <button key={p} onClick={() => setPage(p)}>go {p}</button>
      ))}
      <GlobalRecordingBar page={page} />
      {page === "transcribe" && <Controls />}
    </RecorderProvider>
  );
}
let fetchSpy: ReturnType<typeof fakeFetch>;
const liveCalls = () => fetchSpy.mock.calls.map((c) => `${c[1]?.method ?? "GET"} ${String(c[0])}`).filter((u) => u.includes("/api/live"));
const feed = async (sec: number) => {
  for (let i = 0; i < sec * 4; i++) act(() => tap.onBlock?.(block(0.25), SR));
  await flush();
};

beforeEach(() => {
  localStorage.clear();
  vi.mocked(startUpload).mockClear();
  tap.onBlock = null;
  fetchSpy = fakeFetch((u, i) => {
    if (u === "/api/live/sessions") return { status: 201, body: { session_id: "LS" } };
    if (u.includes("/audio")) {
      const t0 = Number(new URL(u, "http://x").searchParams.get("t0"));
      return { status: 200, body: { segments: [{ start: t0, end: t0 + 2, text: `line at ${t0}`, speaker: null, final: true }], language: "ar" } };
    }
    if (i?.method === "DELETE") return { status: 204 };
    return { status: 200, body: {} };
  });
  vi.stubGlobal("fetch", fetchSpy);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("Live in the app (provider)", () => {
  it("is OFF by default and makes no /api/live calls", async () => {
    installMedia();
    render(<Harness />);
    expect(screen.getByRole("switch", { name: /Live transcript/ })).toHaveAttribute("aria-checked", "false");
    fireEvent.click(screen.getByText("rec"));
    await flush();
    await feed(8);
    fireEvent.click(screen.getByText("stop"));
    await flush();
    expect(liveCalls()).toEqual([]);
    expect(startUpload).toHaveBeenCalledTimes(1);
  });

  it("streams while recording, keeps streaming across page switches, and deletes the session on Stop", async () => {
    installMedia();
    render(<Harness />);
    fireEvent.click(screen.getByRole("switch", { name: /Live transcript/ }));
    expect(localStorage.getItem("liveOn")).toBe("on");
    fireEvent.click(screen.getByText("rec"));
    await flush();
    expect(liveCalls()).toContain("POST /api/live/sessions");
    await feed(4);
    expect(liveCalls()).toContain("POST /api/live/sessions/LS/audio?channel=L&t0=0.000");
    expect(screen.getByRole("log", { name: "Live transcript" })).toHaveTextContent("line at 0");
    fireEvent.click(screen.getByText("go history"));
    await feed(4); // still streaming from another page
    expect(liveCalls()).toContain("POST /api/live/sessions/LS/audio?channel=L&t0=2.000");
    expect(screen.getByRole("region", { name: "Recording in progress" })).toHaveTextContent("line at 2");
    fireEvent.click(screen.getByText("go system"));
    await feed(4);
    expect(liveCalls()).toContain("POST /api/live/sessions/LS/audio?channel=L&t0=6.000");
    fireEvent.click(screen.getByText("go transcribe"));
    fireEvent.click(screen.getByText("stop"));
    await flush();
    expect(liveCalls()).toContain("DELETE /api/live/sessions/LS");
    expect(tap.stopped).toBeGreaterThan(0);
  });

  it("latency change mid-recording alters the next window and persists", async () => {
    installMedia();
    render(<Harness />);
    fireEvent.click(screen.getByRole("switch", { name: /Live transcript/ }));
    fireEvent.click(screen.getByText("rec"));
    await flush();
    await feed(4); // balanced: t0=0 (4 s)
    fireEvent.click(screen.getByRole("button", { name: "Faster" }));
    expect(localStorage.getItem("liveLatency")).toBe("faster");
    await feed(2.5); // faster: next window after 2.5 s, 4.5 s long → t0 = 6.5 − 4.5 = 2
    const bodies = fetchSpy.mock.calls.filter((c) => String(c[0]).includes("/audio")).map((c) => (c[1]!.body as ArrayBuffer).byteLength / 4 / SR);
    expect(bodies).toEqual([4, 4.5]);
    expect(liveCalls().at(-1)).toBe("POST /api/live/sessions/LS/audio?channel=L&t0=2.000");
  });

  it("Mark + M key (not while typing) with an optional note; marks go with the final upload", async () => {
    installMedia();
    render(<Harness />);
    fireEvent.click(screen.getByText("rec"));
    await flush();
    now += 12_340;
    fireEvent.keyDown(window, { key: "m" });
    const note = await screen.findByRole("textbox", { name: /Note for the mark at 00:12/ });
    fireEvent.change(note, { target: { value: "pricing decision" } });
    fireEvent.keyDown(note, { key: "Enter" });
    fireEvent.keyDown(screen.getByRole("textbox", { name: "names" }), { key: "m" }); // typing: no mark
    now += 20_000;
    fireEvent.click(screen.getByRole("button", { name: /Mark/ }));
    fireEvent.keyDown(screen.getByRole("textbox", { name: /Note for the mark at 00:32/ }), { key: "Escape" });
    expect(screen.getByRole("button", { name: /Mark/ })).toHaveTextContent("2");
    fireEvent.click(screen.getByText("stop"));
    await flush();
    expect(vi.mocked(startUpload).mock.calls[0][2]).toMatchObject({ marks: [{ t: 12.3, note: "pricing decision" }, { t: 32.3, note: "" }] });
  });

  it("busy worker: Live shows paused with the reason while recording continues", async () => {
    installMedia();
    fetchSpy = fakeFetch((u) => (u === "/api/live/sessions" ? { status: 409, body: { reason: "busy" } } : { status: 200, body: {} }));
    vi.stubGlobal("fetch", fetchSpy);
    render(<Harness />);
    fireEvent.click(screen.getByRole("switch", { name: /Live transcript/ }));
    fireEvent.click(screen.getByText("rec"));
    await flush();
    expect(screen.getByRole("switch", { name: /Live transcript/ })).toHaveTextContent("· paused");
    expect(screen.getAllByText("Live is paused while another job transcribes; recording continues.").length).toBeGreaterThan(0);
    expect(FakeRecorder.last!.state).toBe("recording");
  });
});
