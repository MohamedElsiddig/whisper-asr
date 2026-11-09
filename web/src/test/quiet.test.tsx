import "fake-indexeddb/auto";
import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

// NewTranscription uploads through this; the recorder hint only needs the upload to succeed.
vi.mock("../lib/upload", () => ({ startUpload: vi.fn(async () => ({ id: "job-quiet" })), useUpload: () => null }));

import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { HostInfo, JobDetail, JobQuiet, Settings } from "../api/types";
import { JobCard } from "../components/JobCard";
import { NewTranscription } from "../components/NewTranscription";
import { QuietHint } from "../components/Quiet";
import { RecorderPanel } from "../components/Recorder";
import { TranscriptionDefaultsCard } from "../components/StorageCards";
import { useRecorder } from "../lib/recorder";
import { RecorderProvider, useRecorderCtx } from "../lib/RecorderContext";
import { dbfs, fmtDb, isQuietTake, liveQuietChip, quietChip, quietNumbers, QUIET_HINT } from "../lib/quiet";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  localStorage.clear();
});

// ---------------------------------------------------------------- copy and numbers (change 34)
describe("quiet speech helpers", () => {
  it("formats levels with the mockup's minus sign", () => {
    expect(fmtDb(-31)).toBe("−31");
    expect(fmtDb(-2.1, 1)).toBe("−2.1");
    expect(fmtDb(-0.2)).toBe("0"); // never "−0"
    expect(fmtDb(18)).toBe("18");
    expect(dbfs(0.1)).toBeCloseTo(-20);
    expect(dbfs(-31)).toBe(-31); // already dBFS
    expect(dbfs(null)).toBeNull();
  });

  it("reads the four 'How this works' numbers from the settings", () => {
    // No settings = the backend's own defaults: target 0.06 (−24.4 dBFS), +18 dB, 12 dB SNR.
    expect(quietNumbers(null)).toEqual({ maxGain: 18, target: -24, below: -42, snr: 12 });
    const s = { quiet_target_rms: 0.01, quiet_max_gain_db: 12, quiet_min_snr_db: 9 } as Settings;
    expect(quietNumbers(s)).toEqual({ maxGain: 12, target: -40, below: -52, snr: 9 });
  });

  it("calls a take quiet only below the threshold", () => {
    expect(isQuietTake(-45, null)).toBe(true);
    expect(isQuietTake(-30, null)).toBe(false); // the default threshold is −42 dBFS
    expect(isQuietTake(null, null)).toBe(false);
  });

  it("has the approved hint for each mode", () => {
    expect(QUIET_HINT.auto).toBe("Measures each recording and boosts quiet speech only when the background is clean.");
    expect(QUIET_HINT.off).toBe("No boost — audio is transcribed exactly as recorded.");
    expect(QUIET_HINT.always).toBe("Boosts quiet speech even when the background is noisy (the noise gets louder too).");
  });

  it("builds every job chip state, with the detail as its tooltip", () => {
    const q = (p: Partial<JobQuiet>): JobQuiet => ({ gain_db: 0, rms_before: -21, rms_after: -21, snr_db: 12, peak: -1.4, reason: "loud", mode: "auto", ...p });
    // The backend's reason is "boost" (not "boosted"): GET /api/jobs/{id} → quiet.reason === "boost".
    expect(quietChip(q({ gain_db: 12, rms_before: -31, rms_after: -19, snr_db: 18, peak: -2.1, reason: "boost" }))).toEqual({
      tone: "ok",
      label: "Quiet speech boosted +12 dB",
      detail: "Speech −31 dBFS → −19 dBFS · background 18 dB quieter · peak −2.1 dBFS",
    });
    expect(quietChip(q({}))).toEqual({ tone: "", label: "Loud enough · no boost", detail: "Speech −21 dBFS · nothing to correct" });
    expect(quietChip(q({ rms_before: -34, snr_db: 7, reason: "noisy" }))).toEqual({
      tone: "warn",
      label: "Noisy background · not boosted",
      detail: "Speech −34 dBFS but background only 7 dB quieter — boosting would raise the hiss",
    });
    expect(quietChip(q({ reason: "off", mode: "off" }))).toEqual({
      tone: "",
      label: "Quiet speech · boost off",
      detail: "Settings → Quiet speech is Off",
    });
    expect(quietChip(q({ gain_db: 9, snr_db: 8, peak: -1.9, reason: "boost", mode: "always" }))).toEqual({
      tone: "ok",
      label: "Quiet speech boosted +9 dB · noisy background",
      detail: "Always mode · background 8 dB quieter · peak −1.9 dBFS",
    });
    expect(quietChip(null)).toBeNull();
    expect(quietChip(q({ reason: "none" }))).toBeNull(); // nothing measured: no chip
  });

  it("says the gain was peak-limited when the clipping guard capped it", () => {
    const limited = quietChip({ gain_db: 6, rms_before: -33, rms_after: -27, snr_db: 21, peak: -7, reason: "boost", mode: "auto", limited: true });
    expect(limited).toEqual({
      tone: "ok",
      label: "Quiet speech boosted +6 dB · peak limit",
      detail: "Speech −33 dBFS → −27 dBFS · background 21 dB quieter · peak −7.0 dBFS — the gain stopped at the −1 dBFS clipping guard",
    });
    // limited wins over the "always · noisy background" suffix: the limit is why the gain stopped.
    const both = quietChip({ gain_db: 6, rms_before: -33, rms_after: -27, snr_db: 8, peak: -7, reason: "boost", mode: "always", limited: true });
    expect(both?.label).toBe("Quiet speech boosted +6 dB · peak limit");
  });

  it("never renders a missing background as '0 dB quieter'", () => {
    const q: JobQuiet = { gain_db: 12, rms_before: -31, rms_after: -19, snr_db: null, peak: -2.1, reason: "boost", mode: "auto" };
    const chip = quietChip(q)!;
    expect(chip.detail).toBe("Speech −31 dBFS → −19 dBFS · no measurable background · peak −2.1 dBFS");
    expect(chip.detail).not.toContain("0 dB quieter");
    expect(quietChip({ ...q, snr_db: null, rms_before: -34, reason: "noisy" })!.detail).toContain("the background is too close to the speech");
  });

  it("builds the Live chip from the reason and/or the gain", () => {
    const detail = "Measured once after 5 s · locked for this session";
    expect(liveQuietChip(12, "boost")).toEqual({ tone: "ok", label: "Quiet boost +12 dB", detail });
    expect(liveQuietChip(12, null)).toEqual({ tone: "ok", label: "Quiet boost +12 dB", detail }); // gain only
    expect(liveQuietChip(null, "boost")).toEqual({ tone: "ok", label: "Quiet boost on", detail }); // reason only, no invented number
    expect(liveQuietChip(6, "boost", true)).toEqual({ tone: "ok", label: "Quiet boost +6 dB · peak limit", detail });
    expect(liveQuietChip(0, "noisy")).toEqual({ tone: "warn", label: "Quiet boost skipped · noisy", detail });
    expect(liveQuietChip(null, null)).toBeNull();
    expect(liveQuietChip(0, "loud")).toBeNull(); // nothing to say
    expect(liveQuietChip(0, "off")).toBeNull(); // the job chip carries the Off state
  });
});

// ---------------------------------------------------------------- System → Storage & access (34a/34b)
describe("Quiet speech settings row", () => {
  const base = { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto" as const };

  it("shows Auto · Off · Always with the matching hint and saves the choice", async () => {
    act(() => setStateForTests({ settings: { ...base } }));
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ ...base, quiet_boost: "always" } as Settings);
    render(<TranscriptionDefaultsCard />);
    const seg = screen.getByRole("group", { name: "Quiet speech" });
    expect(within(seg).getByRole("button", { name: "Auto" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(QUIET_HINT.auto)).toBeInTheDocument();
    fireEvent.click(within(seg).getByRole("button", { name: "Off" }));
    expect(screen.getByText(QUIET_HINT.off)).toBeInTheDocument();
    fireEvent.click(within(seg).getByRole("button", { name: "Always" }));
    expect(within(seg).getByRole("button", { name: "Always" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(QUIET_HINT.always)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ quiet_boost: "always" }));
  });

  it("opens 'How this works' with the numbers behind the boost", () => {
    act(() => setStateForTests({ settings: { ...base, quiet_target_rms: 0.01, quiet_max_gain_db: 12, quiet_min_snr_db: 9 } as Settings }));
    render(<TranscriptionDefaultsCard />);
    const why = screen.getByRole("button", { name: /How this works/ });
    expect(why).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(why);
    expect(why).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("Boost up to")).toBeInTheDocument();
    expect(screen.getByText("+12 dB")).toBeInTheDocument();
    expect(screen.getByText("−40 dBFS")).toBeInTheDocument();
    expect(screen.getByText("−52 dBFS")).toBeInTheDocument();
    expect(screen.getByText("9 dB quieter")).toBeInTheDocument();
    fireEvent.click(why);
    expect(screen.queryByText("Boost up to")).not.toBeInTheDocument();
  });
});

// ---------------------------------------------------------------- job chip (34c/34e)
const segs = [{ idx: 0, start: 0, end: 3, text: "segment 0" }];
const doneJob = (quiet?: JobQuiet | null): JobDetail =>
  ({
    id: "j-quiet",
    status: "done",
    filename: "Weekly sync.m4a",
    audio_sec: 1574.7,
    audio_available: false,
    segment_count: segs.length,
    language: "ar",
    created_at: new Date().toISOString(),
    segments: segs,
    documents: { status: "none", error: null, files: [] },
    quiet,
  }) as unknown as JobDetail;

const quietOf = (p: Partial<JobQuiet>): JobQuiet => ({ gain_db: 0, rms_before: -21, rms_after: -21, snr_db: 12, peak: -1.4, reason: "loud", mode: "auto", ...p });

describe("quiet chip on a finished job", () => {
  it("shows each state on its own line under the meta line", () => {
    act(() => setStateForTests({ settings: null, providers: [] }));
    const { container, unmount } = render(<JobCard job={doneJob(quietOf({ gain_db: 12, rms_before: -31, rms_after: -19, snr_db: 18, peak: -2.1, reason: "boost" }))} onNew={() => {}} />);
    const chip = container.querySelector(".qline .qchip")!;
    expect(chip).toHaveTextContent("Quiet speech boosted +12 dB");
    expect(chip).toHaveAttribute("title", "Speech −31 dBFS → −19 dBFS · background 18 dB quieter · peak −2.1 dBFS");
    expect(container.querySelector(".ch.jh")).toHaveClass("q2");
    unmount();

    const noisy = render(<JobCard job={doneJob(quietOf({ rms_before: -34, snr_db: 7, reason: "noisy" }))} onNew={() => {}} />);
    expect(noisy.container.querySelector(".qchip")).toHaveClass("warn");
    expect(noisy.container.querySelector(".qchip")).toHaveTextContent("Noisy background · not boosted");
    noisy.unmount();

    const loud = render(<JobCard job={doneJob(quietOf({}))} onNew={() => {}} />);
    expect(loud.container.querySelector(".qchip")).not.toHaveClass("ok");
    expect(loud.container.querySelector(".qchip")).toHaveTextContent("Loud enough · no boost");
    loud.unmount();

    const off = render(<JobCard job={doneJob(quietOf({ reason: "off", mode: "off" }))} onNew={() => {}} />);
    expect(off.container.querySelector(".qchip")).toHaveTextContent("Quiet speech · boost off");
    expect(off.container.querySelector(".qchip")).toHaveAttribute("title", "Settings → Quiet speech is Off");
    off.unmount();

    const always = render(<JobCard job={doneJob(quietOf({ gain_db: 9, snr_db: 8, peak: -1.9, reason: "boost", mode: "always" }))} onNew={() => {}} />);
    expect(always.container.querySelector(".qchip")).toHaveTextContent("Quiet speech boosted +9 dB · noisy background");
    expect(always.container.querySelector(".qchip")).toHaveAttribute("title", "Always mode · background 8 dB quieter · peak −1.9 dBFS");
    always.unmount();

    const limited = render(<JobCard job={doneJob(quietOf({ gain_db: 6, rms_before: -33, rms_after: -27, snr_db: 21, peak: -7, reason: "boost", limited: true }))} onNew={() => {}} />);
    expect(limited.container.querySelector(".qchip")).toHaveTextContent("Quiet speech boosted +6 dB · peak limit");
    expect(limited.container.querySelector(".qchip")).toHaveAttribute("title", expect.stringContaining("clipping guard"));
    limited.unmount();
  });

  it("renders the chip from a payload shaped exactly like GET /api/jobs/{id}", () => {
    act(() => setStateForTests({ settings: null, providers: [] }));
    // Copied field-for-field from the contract: the backend's reason is "boost" and snr_db can be null.
    const payload = JSON.parse(`{
      "id": "01JQUIETBOOST0000000000000",
      "status": "done",
      "filename": "voice-note-quiet.ogg",
      "audio_sec": 18.4,
      "audio_available": true,
      "segment_count": 1,
      "language": "en",
      "created_at": "2026-10-23T09:12:00Z",
      "finished_at": "2026-10-23T09:12:21Z",
      "queue_position": null,
      "segments": [{"idx": 0, "start": 0, "end": 3, "text": "segment 0"}],
      "documents": {"status": "none", "error": null, "files": []},
      "quiet": {
        "gain_db": 12.4,
        "rms_before": -36.8,
        "rms_after": -24.4,
        "snr_db": null,
        "peak": -13.1,
        "reason": "boost",
        "mode": "auto"
      }
    }`) as JobDetail;
    const { container } = render(<JobCard job={payload} onNew={() => {}} />);
    const chip = container.querySelector(".qchip")!;
    expect(chip).toHaveTextContent("Quiet speech boosted +12 dB");
    expect(chip).toHaveClass("ok");
    expect(chip).toHaveAttribute("title", "Speech −37 dBFS → −24 dBFS · no measurable background · peak −13.1 dBFS");
  });

  it("shows no chip when the backend reports no measurement", () => {
    act(() => setStateForTests({ settings: null, providers: [] }));
    const none = render(<JobCard job={doneJob(null)} onNew={() => {}} />);
    expect(none.container.querySelector(".qchip")).toBeNull();
    expect(none.container.querySelector(".ch.jh")).not.toHaveClass("q2");
    none.unmount();
    const absent = render(<JobCard job={doneJob()} onNew={() => {}} />);
    expect(absent.container.querySelector(".qchip")).toBeNull();
  });

  it("says the same thing on the Mac and on Linux", () => {
    act(() => setStateForTests({ settings: null, providers: [] }));
    const mac = render(<JobCard job={doneJob(quietOf({ gain_db: 12, reason: "boost" }))} onNew={() => {}} />);
    const macChip = mac.container.querySelector(".qchip")!.outerHTML;
    mac.unmount();
    act(() => setStateForTests({ host: { platform: "linux" } as HostInfo }));
    const linux = render(<JobCard job={doneJob(quietOf({ gain_db: 12, reason: "boost" }))} onNew={() => {}} />);
    expect(linux.container.querySelector(".qchip")!.outerHTML).toBe(macChip);
  });
});

// ---------------------------------------------------------------- recorder hint (34f)
describe("recorder hint after a quiet take", () => {
  it("is one dismissible line with the mode's copy", () => {
    const on = vi.fn(), dismiss = vi.fn();
    const { rerender } = render(<QuietHint mode="auto" onTurnOn={on} onDismiss={dismiss} />);
    expect(screen.getByRole("status")).toHaveTextContent("That recording was quiet — it will be boosted before transcription.");
    expect(screen.queryByRole("button", { name: "Turn it on" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(dismiss).toHaveBeenCalledTimes(1);

    rerender(<QuietHint mode="off" onTurnOn={on} onDismiss={dismiss} />);
    expect(screen.getByRole("status")).toHaveTextContent("That recording was quiet — quiet speech boost is off, so it is transcribed as recorded.");
    fireEvent.click(screen.getByRole("button", { name: "Turn it on" }));
    expect(on).toHaveBeenCalledTimes(1);
  });
});

// ---------------------------------------------------------------- browser fakes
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
  stop() {
    if (this.state === "inactive") return;
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["abc"], { type: "audio/webm" }) });
    setTimeout(() => this.dispatchEvent(new Event("stop")), 0);
  }
}

/** A microphone that measures −50 dBFS (rms 0.003): well below the −38 dBFS quiet threshold. */
function installQuietMic() {
  const track = { label: "Quiet mic", stop: vi.fn(), getSettings: () => ({ deviceId: "d" }), addEventListener: vi.fn() };
  const stream = { getAudioTracks: () => [track], getTracks: () => [track] };
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: vi.fn().mockResolvedValue(stream), enumerateDevices: vi.fn().mockResolvedValue([]) },
  });
  class Ctx {
    createAnalyser() {
      return { fftSize: 8, getFloatTimeDomainData: (buf: Float32Array) => buf.fill(0.003) };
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
}

const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 20)); });

describe("quiet take in the recorder", () => {
  it("keeps the loudest level of the last take and clears it on the next one", async () => {
    installQuietMic();
    const { result } = renderHook(() => useRecorder());
    expect(result.current.lastPeakDb).toBeNull();
    await act(async () => {
      await result.current.start();
    });
    expect(result.current.lastPeakDb).toBeNull(); // still recording
    await act(async () => {
      await result.current.stop();
    });
    expect(result.current.lastPeakDb).toBe(-50);
    await act(async () => {
      await result.current.start();
    });
    expect(result.current.lastPeakDb).toBeNull();
  });

  it("tells the owner a quiet recording will be boosted, and can be dismissed", async () => {
    installQuietMic();
    act(() => setStateForTests({ settings: { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto", quiet_boost: "auto" } as Settings }));
    render(
      <RecorderProvider>
        <NewTranscription />
      </RecorderProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Record" }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: /Stop & transcribe/ }));
    await flush();
    expect(screen.getByRole("status")).toHaveTextContent("That recording was quiet — it will be boosted before transcription.");
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("offers 'Turn it on' when the setting is Off, and saves Auto", async () => {
    installQuietMic();
    act(() => setStateForTests({ settings: { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto", quiet_boost: "off" } as Settings }));
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ quiet_boost: "auto" } as Settings);
    render(
      <RecorderProvider>
        <NewTranscription />
      </RecorderProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Record" }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: /Stop & transcribe/ }));
    await flush();
    expect(screen.getByRole("status")).toHaveTextContent("quiet speech boost is off, so it is transcribed as recorded.");
    fireEvent.click(screen.getByRole("button", { name: "Turn it on" }));
    await flush();
    expect(save).toHaveBeenCalledWith({ quiet_boost: "auto" });
    expect(screen.queryByRole("status")).toBeNull();
  });
});

// ---------------------------------------------------------------- Live chip (34)
function fakeFetch(body: unknown) {
  return vi.fn(async () => new Response(JSON.stringify(body), { status: 201, headers: { "Content-Type": "application/json" } }));
}

function LiveHarness() {
  const c = useRecorderCtx();
  return (
    <>
      <button onClick={() => c.start("mic", { language: "auto", prompt: "", workerId: null })}>rec</button>
      {c.active && <RecorderPanel rec={c.rec} onStop={() => {}} busy={false} />}
    </>
  );
}

async function startLiveRecording() {
  localStorage.setItem("liveOn", "on");
  installQuietMic();
  render(
    <RecorderProvider>
      <LiveHarness />
    </RecorderProvider>,
  );
  fireEvent.click(screen.getByText("rec"));
  await flush();
}

describe("Live quiet chip in the recorder bar", () => {
  it("shows the gain measured once, locked for the session", async () => {
    // The real shape: `quiet` is a record like a job's, not a reason string.
    vi.stubGlobal("fetch", fakeFetch({ session_id: "LS", gain_db: 12, quiet: { reason: "boost", gain_db: 12, rms_before: -31, rms_after: -19, snr_db: 18, peak: -2.1, mode: "auto" } }));
    await startLiveRecording();
    const chip = await screen.findByText("Quiet boost +12 dB");
    expect(chip).toHaveAttribute("title", "Measured once after 5 s · locked for this session");
    expect(chip).toHaveClass("ok");
  });

  it("works from the reason alone, with no gain to show", async () => {
    vi.stubGlobal("fetch", fakeFetch({ session_id: "LS", quiet: { reason: "boost" } }));
    await startLiveRecording();
    const chip = await screen.findByText("Quiet boost on");
    expect(chip).toHaveClass("ok");
  });

  it("says the boost was skipped when the background is noisy", async () => {
    vi.stubGlobal("fetch", fakeFetch({ session_id: "LS", gain_db: 0, quiet: { reason: "noisy", gain_db: 0 } }));
    await startLiveRecording();
    const chip = await screen.findByText("Quiet boost skipped · noisy");
    expect(chip).toHaveClass("warn");
    expect(chip).toHaveAttribute("title", "Measured once after 5 s · locked for this session");
  });

  it("marks a peak-limited Live gain", async () => {
    vi.stubGlobal("fetch", fakeFetch({ session_id: "LS", gain_db: 6, quiet: { reason: "boost", gain_db: 6, limited: true } }));
    await startLiveRecording();
    expect(await screen.findByText("Quiet boost +6 dB · peak limit")).toHaveClass("ok");
  });

  it("shows no chip when the backend reports nothing", async () => {
    vi.stubGlobal("fetch", fakeFetch({ session_id: "LS" }));
    await startLiveRecording();
    await flush();
    expect(document.querySelector(".recq")).toBeNull();
  });
});
