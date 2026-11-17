import "fake-indexeddb/auto";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/upload", () => ({ startUpload: vi.fn(async () => ({ id: "job1" })), useUpload: () => null }));
import { startUpload } from "../lib/upload";
import { EndedEarlyNotice, GlobalRecordingBar, RecoveryCard } from "../components/RecordingBar";
import { backupChunk, findUnfinished } from "../lib/recBackup";
import { RecorderProvider, useRecorderCtx } from "../lib/RecorderContext";
import type { Page } from "../lib/router";
import type { CalendarEvent } from "../api/types";

/** MediaRecorder fake: chunks are emitted on demand; stop() flushes a final chunk and fires "stop". */
class FakeRecorder extends EventTarget {
  static last: FakeRecorder | null = null;
  state: "inactive" | "recording" = "inactive";
  mimeType = "audio/webm;codecs=opus";
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  constructor(public stream: unknown) {
    super();
    FakeRecorder.last = this;
  }
  static isTypeSupported() {
    return true;
  }
  start() {
    this.state = "recording";
  }
  emit(text: string) {
    this.ondataavailable?.({ data: new Blob([text]) });
  }
  stop() {
    if (this.state === "inactive") return;
    this.state = "inactive";
    this.emit("Z");
    setTimeout(() => this.dispatchEvent(new Event("stop")), 0);
  }
}

let now = 0;
const handlers: Record<string, (() => void)[]> = {};
function track(name: string) {
  return {
    label: name,
    stop: vi.fn(),
    getSettings: () => ({ deviceId: name }),
    addEventListener: (ev: string, fn: () => void) => (handlers[`${name}:${ev}`] ||= []).push(fn),
  };
}
function installFakes() {
  for (const k of Object.keys(handlers)) delete handlers[k];
  const mic = track("mic");
  const sys = track("sys");
  const video = { stop: vi.fn() };
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: {
      getUserMedia: vi.fn().mockResolvedValue({ getAudioTracks: () => [mic], getTracks: () => [mic] }),
      getDisplayMedia: vi.fn().mockResolvedValue({ getVideoTracks: () => [video], getAudioTracks: () => [sys], getTracks: () => [sys], removeTrack: vi.fn() }),
      enumerateDevices: vi.fn().mockResolvedValue([]),
    },
  });
  const node = () => ({ connect: vi.fn((n: unknown) => n), disconnect: vi.fn(), gain: { value: 1 } });
  class Ctx {
    createAnalyser() {
      return { fftSize: 0, getFloatTimeDomainData: () => {} };
    }
    createMediaStreamSource() {
      return node();
    }
    createChannelMerger() {
      return node();
    }
    createGain() {
      return node();
    }
    createMediaStreamDestination() {
      return { channelCount: 0, stream: { id: "stereo" } };
    }
    close() {
      return Promise.resolve();
    }
  }
  vi.stubGlobal("MediaStream", class {});
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  vi.stubGlobal("AudioContext", Ctx);
  vi.stubGlobal("requestAnimationFrame", () => 0);
  vi.stubGlobal("cancelAnimationFrame", () => {});
  now = 1000;
  vi.spyOn(performance, "now").mockImplementation(() => now);
}

const OPTS = { language: "auto" as const, prompt: "", workerId: null, noteId: "n1" }; // #82-2: a take into a note
// #80-16 [sample] event
const EV: CalendarEvent = { account_id: "cal_work", uid: "ev-q4", starts_at: new Date(Date.now() - 600_000).toISOString(), ends_at: new Date(Date.now() + 3_600_000).toISOString(), title: "Q4 launch sync", platform: "teams", has_conference: true, all_day: false, attendees: [{ name: "Alex Example", email: "alex@example.com" }] };
function Controls() {
  const c = useRecorderCtx();
  return (
    <div>
      <button onClick={() => c.start("mic", OPTS)}>rec mic</button>
      <button onClick={() => c.start("call", OPTS)}>rec call</button>
      <button onClick={() => void c.stopAndUpload()}>stop</button>
      <button onClick={() => c.discard()}>discard</button>
      <button onClick={() => c.setEvent(EV)}>link event</button>
      <button onClick={() => c.setEvent({ ...EV, ends_at: new Date(Date.now() - 1000).toISOString() })}>link ended event</button>
    </div>
  );
}
function Phase() {
  const c = useRecorderCtx();
  return <output data-testid="phase">{c.rec.st.phase}</output>;
}
/** A tiny app: the recorder controls exist only on "transcribe", like the real page. */
function Harness({ confirmFn = () => true }: { confirmFn?: (m: string) => boolean }) {
  const [page, setPage] = useState<Page>("transcribe");
  return (
    <RecorderProvider confirmFn={confirmFn}>
      {(["transcribe", "history", "system"] as Page[]).map((p) => (
        <button key={p} onClick={() => setPage(p)}>go {p}</button>
      ))}
      <GlobalRecordingBar page={page} />
      <RecoveryCard />
      <EndedEarlyNotice />
      {page === "transcribe" && <Controls />}
      <Phase />
    </RecorderProvider>
  );
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 10)); });
const upload = vi.mocked(startUpload);

beforeEach(async () => {
  upload.mockClear();
  // a fresh backup database per test
  await new Promise((r) => {
    const q = indexedDB.deleteDatabase("whisper-rec-backup");
    q.onsuccess = q.onerror = q.onblocked = () => r(null);
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("P3.4 safe recording", () => {
  it("keeps recording across Transcribe → History → System → Transcribe, and Stop uploads the whole recording", async () => {
    installFakes();
    render(<Harness />);
    fireEvent.click(screen.getByText("rec mic"));
    await flush();
    expect(screen.getByTestId("phase")).toHaveTextContent("recording");
    act(() => FakeRecorder.last!.emit("AAAAA")); // first 5 s
    fireEvent.click(screen.getByText("go history"));
    expect(FakeRecorder.last!.state).toBe("recording"); // the old bug: unmounting the card stopped this
    expect(screen.getByRole("region", { name: "Recording in progress" })).toBeInTheDocument();
    act(() => FakeRecorder.last!.emit("BBBBB"));
    fireEvent.click(screen.getByText("go system"));
    now += 600_000;
    fireEvent.click(screen.getByText("go transcribe"));
    expect(screen.queryByRole("region", { name: "Recording in progress" })).toBeNull(); // the page has its own recorder panel
    fireEvent.click(screen.getByText("stop"));
    await flush();
    expect(upload).toHaveBeenCalledTimes(1);
    const [blob, name, opts] = upload.mock.calls[0];
    expect(blob.size).toBe(11); // AAAAA + BBBBB + final flush
    expect(name).toMatch(/^recording-\d{4}-\d{2}-\d{2}-\d{6}\.webm$/);
    expect(opts).toMatchObject({ source: "record", channels: 1 });
    expect(screen.getByTestId("phase")).toHaveTextContent("idle");
  });

  it("publishes the recording bar's height so the System tab strip can stick under it (change 32a)", async () => {
    installFakes();
    // jsdom has no layout: give every element a height so the measured value is visible.
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(41);
    const { container } = render(
      <div className="main">
        <Harness />
      </div>,
    );
    const main = container.querySelector(".main") as HTMLElement;
    expect(main.style.getPropertyValue("--recbar-h")).toBe("");
    fireEvent.click(screen.getByText("rec mic"));
    await flush();
    fireEvent.click(screen.getByText("go system"));
    expect(screen.getByRole("region", { name: "Recording in progress" })).toBeInTheDocument();
    expect(main.style.getPropertyValue("--recbar-h")).toBe("41px");
    // No bar on the recorder page (it has its own panel): the token goes back to the 0 default.
    fireEvent.click(screen.getByText("go transcribe"));
    expect(main.style.getPropertyValue("--recbar-h")).toBe("");
  });

  it("stopping the screen share keeps recording the mic, offers Re-share, and Stop uploads ONE 2-channel job (22a)", async () => {
    installFakes();
    render(<Harness />);
    fireEvent.click(screen.getByText("rec call"));
    await flush();
    expect(screen.getByTestId("phase")).toHaveTextContent("recording");
    act(() => FakeRecorder.last!.emit("BEFORE")); // 6 bytes of the call
    fireEvent.click(screen.getByText("go history")); // the bar shows the state on other pages
    act(() => handlers["sys:ended"].forEach((f) => f())); // user pressed Chrome's "Stop sharing"
    await flush();
    expect(upload).not.toHaveBeenCalled(); // nothing ends, nothing is discarded
    expect(screen.getByTestId("phase")).toHaveTextContent("recording");
    expect(FakeRecorder.last!.state).toBe("recording");
    expect(screen.getByRole("alert")).toHaveTextContent("Call audio stopped");
    act(() => FakeRecorder.last!.emit("MICONLY")); // R is silent meanwhile, the mic keeps going
    const gdm = vi.mocked(navigator.mediaDevices.getDisplayMedia);
    fireEvent.click(screen.getByRole("button", { name: "Re-share" }));
    await flush();
    expect(gdm).toHaveBeenCalledTimes(2); // one click re-runs getDisplayMedia
    expect(screen.queryByText("Call audio stopped")).toBeNull(); // R reconnected
    act(() => FakeRecorder.last!.emit("AFTER"));
    fireEvent.click(screen.getByText("go transcribe"));
    fireEvent.click(screen.getByText("stop"));
    await flush();
    expect(upload).toHaveBeenCalledTimes(1);
    const [blob, name, opts] = upload.mock.calls[0];
    expect(blob.size).toBe(6 + 7 + 5 + 1); // before + mic-only stretch + after + final flush, one file
    expect(name).toMatch(/^call-\d{4}-\d{2}-\d{2}-\d{6}\.webm$/); // not "ended-early"
    expect(opts).toMatchObject({ channels: 2, source: "record" });
  });

  it("a disconnected microphone also uploads the partial audio", async () => {
    installFakes();
    render(<Harness />);
    fireEvent.click(screen.getByText("rec mic"));
    await flush();
    act(() => FakeRecorder.last!.emit("MIC"));
    act(() => handlers["mic:ended"].forEach((f) => f()));
    await flush();
    expect(upload).toHaveBeenCalledTimes(1);
    expect(upload.mock.calls[0][1]).toMatch(/-ended-early\.webm$/);
  });

  it("backs chunks up to IndexedDB and offers Recover after a reload; Upload clears the backup", async () => {
    installFakes();
    const first = render(<Harness />);
    fireEvent.click(screen.getByText("rec mic"));
    await flush();
    now += 12_000;
    act(() => FakeRecorder.last!.emit("BACKUP-1"));
    act(() => FakeRecorder.last!.emit("BACKUP-2"));
    await waitFor(async () => expect((await findUnfinished())?.blob.size).toBe(16));
    first.unmount(); // the tab crashed / reloaded before Stop
    vi.unstubAllGlobals();
    render(<Harness />);
    expect(await screen.findByText("Recover unsaved recording (00:12)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Upload/ }));
    await flush();
    expect(upload).toHaveBeenCalledTimes(1);
    expect(upload.mock.calls[0][0].size).toBe(16);
    expect(upload.mock.calls[0][1]).toMatch(/-recovered\.webm$/);
    expect(upload.mock.calls[0][2]).toMatchObject({ noteId: "n1" }); // the backup meta keeps the note (#82-2)
    await waitFor(async () => expect(await findUnfinished()).toBeNull());
  });

  it("#80-16: a linked take uploads as source=meeting with the event; the next take starts unlinked", async () => {
    installFakes();
    render(<Harness />);
    fireEvent.click(screen.getByText("link event")); // linked before Record
    fireEvent.click(screen.getByText("rec mic"));
    await flush();
    act(() => FakeRecorder.last!.emit("A"));
    fireEvent.click(screen.getByText("stop"));
    await flush();
    expect(upload.mock.calls[0][2]).toMatchObject({ source: "meeting", meeting: { title: "Q4 launch sync", platform: "teams", event: EV } });
    fireEvent.click(screen.getByText("rec mic"));
    await flush();
    act(() => FakeRecorder.last!.emit("B"));
    fireEvent.click(screen.getByText("stop"));
    await flush();
    expect(upload.mock.calls[1][2]).toMatchObject({ source: "record" });
    expect(upload.mock.calls[1][2]).not.toHaveProperty("meeting");
  });

  it("#80-16: a link made while recording goes with an ended-early upload; Discard drops it", async () => {
    installFakes();
    render(<Harness />);
    fireEvent.click(screen.getByText("rec mic"));
    await flush();
    fireEvent.click(screen.getByText("link event"));
    fireEvent.click(screen.getByText("discard"));
    fireEvent.click(screen.getByText("rec mic"));
    await flush();
    act(() => FakeRecorder.last!.emit("MIC"));
    act(() => handlers["mic:ended"].forEach((f) => f()));
    await flush();
    expect(upload.mock.calls[0][2]).toMatchObject({ source: "record" }); // the discarded take's link did not carry over
    fireEvent.click(screen.getByText("rec mic"));
    await flush();
    fireEvent.click(screen.getByText("link event"));
    act(() => FakeRecorder.last!.emit("MIC"));
    act(() => handlers["mic:ended"].forEach((f) => f()));
    await flush();
    expect(upload.mock.calls[1][2]).toMatchObject({ source: "meeting" });
  });

  it("#80-16 W1: a link to an event that is already over is dropped at Record", async () => {
    installFakes();
    render(<Harness />);
    fireEvent.click(screen.getByText("link ended event"));
    fireEvent.click(screen.getByText("rec mic"));
    await flush();
    act(() => FakeRecorder.last!.emit("A"));
    fireEvent.click(screen.getByText("stop"));
    await flush();
    expect(upload.mock.calls[0][2]).toMatchObject({ source: "record" });
    expect(upload.mock.calls[0][2]).not.toHaveProperty("meeting");
  });

  it("#80-16: a recovered take does not keep the link", async () => {
    installFakes();
    const first = render(<Harness />);
    fireEvent.click(screen.getByText("link event"));
    fireEvent.click(screen.getByText("rec mic"));
    await flush();
    act(() => FakeRecorder.last!.emit("BACKUP-1"));
    await waitFor(async () => expect((await findUnfinished())?.blob.size).toBe(8));
    first.unmount();
    vi.unstubAllGlobals();
    render(<Harness />);
    fireEvent.click(await screen.findByRole("button", { name: /Upload/ }));
    await flush();
    expect(upload.mock.calls[0][2]).toMatchObject({ source: "record" });
    expect(upload.mock.calls[0][2]).not.toHaveProperty("meeting");
  });

  it("Discard over 10 s asks first; cancelling keeps recording, confirming drops audio and backup", async () => {
    installFakes();
    const answers = [false, true];
    const confirmFn = vi.fn(() => answers.shift()!);
    render(<Harness confirmFn={confirmFn} />);
    fireEvent.click(screen.getByText("rec mic"));
    await flush();
    act(() => FakeRecorder.last!.emit("KEEP"));
    now += 15_000;
    fireEvent.click(screen.getByText("discard"));
    expect(confirmFn).toHaveBeenCalledWith(expect.stringMatching(/Discard this 00:15 recording/));
    expect(screen.getByTestId("phase")).toHaveTextContent("recording");
    fireEvent.click(screen.getByText("discard"));
    await flush();
    expect(screen.getByTestId("phase")).toHaveTextContent("idle");
    expect(upload).not.toHaveBeenCalled();
    await waitFor(async () => expect(await findUnfinished()).toBeNull());
  });

  it("asks before closing or reloading the tab while recording", async () => {
    installFakes();
    render(<Harness />);
    fireEvent.click(screen.getByText("rec mic"));
    await flush();
    const ev = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(ev);
    expect(ev.defaultPrevented).toBe(true);
  });

  it("backup module is a no-op without IndexedDB", async () => {
    vi.stubGlobal("indexedDB", undefined);
    expect(await backupChunk({ sid: "s", startedAt: 0, updatedAt: 0, mime: "audio/webm", ext: "webm", channels: 1, durationSec: 1, language: "auto", prompt: "", workerId: null }, 0, new Blob(["x"]))).toBe(false);
    expect(await findUnfinished()).toBeNull();
  });
});
