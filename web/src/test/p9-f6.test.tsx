/**
 * P9 F6: 79-8 A the one-time recording notice (+ the line under Record, Show it again), 79-12 the Notes tile, 79-11
 * Clear all history's "Also delete notes". Every value is [sample]; every request is a spy.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
vi.mock("../lib/upload", () => ({ startUpload: vi.fn(), useUpload: () => null, cancelUpload: vi.fn(), dismissUpload: vi.fn() }));
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Consent, HistorySummary, Settings } from "../api/types";
import { HistoryBlock } from "../components/HistoryBlock";
import { NewTranscription } from "../components/NewTranscription";
import { NotesCard, TranscriptionDefaultsCard } from "../components/StorageCards";
import { RecorderProvider } from "../lib/RecorderContext";

const consent = (at: string | null): Consent => ({ acknowledged_at: at, version: 1, text: { en: "[sample]", ar: "[sample]" } });
const settings = (o: Partial<Settings> = {}) => ({ audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto", ...o }) as Settings;
const flush = async () => {
  for (let i = 0; i < 4; i++) await act(async () => { await Promise.resolve(); });
};

let gum: ReturnType<typeof vi.fn>;
beforeEach(() => {
  gum = vi.fn(() => new Promise(() => {})); // the mic prompt never answers: "recording started" = it was asked
  vi.stubGlobal("MediaRecorder", class {});
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: gum, enumerateDevices: async () => [], addEventListener() {}, removeEventListener() {} } });
  act(() => setStateForTests({ settings: settings(), jobs: [], jobsLoaded: true }));
});
afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
  vi.unstubAllGlobals();
});

const mountNew = () => render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
const record = () => fireEvent.click(screen.getByRole("button", { name: "Record" }));

describe("79-8 A recording notice", () => {
  it("Live on, never acknowledged: the alertdialog comes first; I understand records, saves it once, and leaves the line", async () => {
    localStorage.setItem("liveOn", "on");
    vi.spyOn(api, "consent").mockResolvedValue(consent(null));
    const ack = vi.spyOn(api, "acknowledgeConsent").mockResolvedValue(consent("2026-11-11T10:00:00Z"));
    mountNew();
    await flush();
    expect(screen.queryByText("Recording others? Tell them and get their OK.")).toBeNull();
    record();
    const dlg = screen.getByRole("alertdialog", { name: "Recording other people?" });
    expect(dlg).toHaveTextContent("A reminder, not legal advice. Shown once; dictation never asks.");
    expect(gum).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus(); // Enter never starts recording others
    fireEvent.click(screen.getByRole("button", { name: "I understand — start recording" }));
    await waitFor(() => expect(gum).toHaveBeenCalledTimes(1));
    expect(ack).toHaveBeenCalledWith();
    await flush();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("Cancel records nothing and does not acknowledge; Escape closes it too", async () => {
    localStorage.setItem("liveOn", "on");
    vi.spyOn(api, "consent").mockResolvedValue(consent(null));
    const ack = vi.spyOn(api, "acknowledgeConsent");
    mountNew();
    await flush();
    record();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    record();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(gum).not.toHaveBeenCalled();
    expect(ack).not.toHaveBeenCalled();
  });

  it("mic only with Live off never asks", async () => {
    vi.spyOn(api, "consent").mockResolvedValue(consent(null));
    mountNew();
    await flush();
    record();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    await waitFor(() => expect(gum).toHaveBeenCalledTimes(1));
  });

  it("already acknowledged: no dialog, the reminder line sits under Record", async () => {
    localStorage.setItem("liveOn", "on");
    vi.spyOn(api, "consent").mockResolvedValue(consent("2026-11-11T10:00:00Z"));
    mountNew();
    await flush();
    expect(screen.getByText("Recording others? Tell them and get their OK.")).toBeInTheDocument();
    record();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    await waitFor(() => expect(gum).toHaveBeenCalledTimes(1));
  });

  it("an older server (no /api/consent) records straight away — not enforced", async () => {
    localStorage.setItem("liveOn", "on");
    vi.spyOn(api, "consent").mockRejectedValue(new Error("404"));
    mountNew();
    await flush();
    record();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    await waitFor(() => expect(gum).toHaveBeenCalledTimes(1));
  });

  it("Arabic browser + call audio: the Arabic notice, right to left", async () => {
    vi.resetModules();
    const lang = Object.getOwnPropertyDescriptor(Navigator.prototype, "language")!;
    const ua = Object.getOwnPropertyDescriptor(Navigator.prototype, "userAgent")!;
    Object.defineProperty(Navigator.prototype, "language", { configurable: true, get: () => "ar-SA" });
    Object.defineProperty(Navigator.prototype, "userAgent", { configurable: true, get: () => "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/141.0 Safari/537.36" });
    (navigator.mediaDevices as unknown as { getDisplayMedia: () => void }).getDisplayMedia = () => {};
    try {
      const { api: api2 } = await import("../api/client");
      const { setStateForTests: set2 } = await import("../api/store");
      const { NewTranscription: NT } = await import("../components/NewTranscription");
      const { RecorderProvider: RP } = await import("../lib/RecorderContext");
      act(() => set2({ settings: settings(), jobs: [], jobsLoaded: true }));
      vi.spyOn(api2, "consent").mockResolvedValue(consent(null));
      localStorage.setItem("recSrc", "call");
      render(<RP confirmFn={() => true}><NT /></RP>);
      await flush();
      fireEvent.click(screen.getByRole("button", { name: "Recording options: Mic only or Mic + call audio" }));
      fireEvent.click(screen.getByRole("menuitem", { name: /Mic \+ call audio/ }));
      const dlg = screen.getByRole("alertdialog", { name: "هل تسجّل أشخاصًا آخرين؟" });
      expect(dlg).toHaveAttribute("dir", "rtl");
      expect(dlg).toHaveAttribute("lang", "ar");
      expect(screen.getByRole("button", { name: "فهمت — ابدأ التسجيل" })).toBeInTheDocument();
      expect(gum).not.toHaveBeenCalled();
    } finally {
      Object.defineProperty(Navigator.prototype, "language", lang);
      Object.defineProperty(Navigator.prototype, "userAgent", ua);
    }
  });

  it("Transcription defaults → Recording notice: the date, and Show it again resets it", async () => {
    vi.spyOn(api, "consent").mockResolvedValue(consent("2026-11-11T10:00:00Z"));
    const reset = vi.spyOn(api, "resetConsent").mockResolvedValue(consent(null));
    render(<TranscriptionDefaultsCard />);
    await flush();
    expect(screen.getByText("Acknowledged 11 Nov")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show it again" }));
    expect(reset).toHaveBeenCalled();
    await flush();
    expect(screen.getByText("Not shown yet")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show it again" })).toBeNull();
  });
});

describe("79-12 Notes tile", () => {
  it("on by default, saves on toggle, shows Trash 30 days and the counts", async () => {
    vi.spyOn(api, "noteFolders").mockResolvedValue([
      { id: "f1", name: "Meetings", system: "meetings", position: 0, count: 7 },
      { id: "f2", name: "Videos", system: "videos", position: 1, count: 3 },
    ]);
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue(settings({ notes_auto_create: false }));
    render(<NotesCard />);
    await flush();
    const sw = screen.getByRole("switch", { name: "Note for each recording" });
    expect(sw).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("30 days")).toBeInTheDocument();
    expect(screen.getByText("10 notes · 2 folders")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Notes" })).toHaveAttribute("href", "#/notes");
    fireEvent.click(sw);
    expect(save).toHaveBeenCalledWith({ notes_auto_create: false });
    await waitFor(() => expect(sw).toHaveAttribute("aria-checked", "false"));
  });

  it("#84-3 Draft my notes automatically: on by default, saves notes_auto_draft on toggle", async () => {
    vi.spyOn(api, "noteFolders").mockResolvedValue([]);
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue(settings({ notes_auto_draft: false }));
    render(<NotesCard />);
    const sw = screen.getByRole("switch", { name: "Draft my notes automatically" });
    expect(sw).toHaveAttribute("aria-checked", "true");
    expect(sw).toHaveAccessibleDescription(/only when your voice is matched \(65 %\+ or This is me\)/);
    fireEvent.click(sw);
    expect(save).toHaveBeenCalledWith({ notes_auto_draft: false });
    await waitFor(() => expect(sw).toHaveAttribute("aria-checked", "false"));
    expect(screen.getByRole("switch", { name: "Note for each recording" })).toHaveAttribute("aria-checked", "true");
  });

  it("a failed save says so and the switch goes back", async () => {
    vi.spyOn(api, "noteFolders").mockRejectedValue(new Error("x"));
    vi.spyOn(api, "saveSettings").mockRejectedValue(new Error("[sample] down"));
    render(<NotesCard />);
    fireEvent.click(screen.getByRole("switch", { name: "Note for each recording" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't save: [sample] down");
    expect(screen.getByRole("switch", { name: "Note for each recording" })).toHaveAttribute("aria-checked", "true");
  });
});

describe("79-11 Clear all history: Also delete notes", () => {
  const SUMMARY: HistorySummary = { jobs: 3, recordings: 3, transcripts: 3, documents: 0, bytes: 0, notes: 10 };
  const mount = () => {
    vi.spyOn(api, "historySummary").mockResolvedValue(SUMMARY);
    vi.spyOn(api, "historyClear").mockResolvedValue({ state: "idle", done: 0, total: 0, per_kind: { recordings: 0, transcripts: 0, documents: 0 }, bytes_freed: 0, error: null, started_at: null, finished_at: null });
    const post = vi.spyOn(api, "clearHistory").mockResolvedValue({ started: true, summary: SUMMARY });
    render(<HistoryBlock />);
    return post;
  };

  it("unticked by default with the count; the delete keeps notes", async () => {
    const post = mount();
    await flush();
    expect(screen.getByText(/Kept: notes \(unless you tick them\)/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    const box = screen.getByRole("checkbox", { name: /Also delete notes/ });
    expect(box).not.toBeChecked();
    expect(screen.getByText(/10 notes with their summaries/)).toBeInTheDocument();
    expect(screen.getByText(/Notes, workers, settings, vocabulary and providers stay/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));
    expect(post).toHaveBeenCalledWith(false);
  });

  it("ticked sends include_notes, and the tick resets when the confirm opens again", async () => {
    const post = mount();
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /Also delete notes/ }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    expect(screen.getByRole("checkbox", { name: /Also delete notes/ })).not.toBeChecked();
    fireEvent.click(screen.getByRole("checkbox", { name: /Also delete notes/ }));
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));
    expect(post).toHaveBeenCalledWith(true);
  });

  it("the client puts include_notes in the body only when ticked", async () => {
    vi.restoreAllMocks();
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(JSON.stringify({ started: true, summary: SUMMARY }), { status: 202 }));
    await api.clearHistory(true);
    await api.clearHistory();
    const bodies = fetchSpy.mock.calls.map((c) => JSON.parse(String((c[1] as RequestInit).body)));
    expect(bodies).toEqual([{ confirm: true, include_notes: true }, { confirm: true }]);
  });
});
