import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { getState, setStateForTests } from "../api/store";
import type { Settings } from "../api/types";
import { audioDeletedNote, deletionSummary } from "../lib/format";
import { AccessPasswordCard, lowers, RetentionCard, TranscriptionDefaultsCard } from "../components/StorageCards";
import { SectionLayout, TileReportProvider } from "../components/SystemLayout";

afterEach(() => vi.restoreAllMocks());

describe("retention helpers", () => {
  it("knows when a window shrinks", () => {
    expect(lowers(null, 30)).toBe(true);
    expect(lowers(7, 3)).toBe(true);
    expect(lowers(7, 10)).toBe(false);
    expect(lowers(7, null)).toBe(false);
  });
  it("summarises deletions and audio notes", () => {
    expect(deletionSummary({ audio: 3, transcripts: 12, documents: 0 })).toBe("3 audio files and 12 transcripts");
    expect(deletionSummary({ audio: 1, transcripts: 0, documents: 2 })).toBe("1 audio file and 2 documents");
    expect(audioDeletedNote(7)).toBe("audio deleted after 7 days");
    expect(audioDeletedNote(0)).toBe("audio deleted after transcription");
  });
});

describe("#71-8 Retention card", () => {
  const settings = { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto" as const };
  it("dry-runs a lowered window and confirms before deleting", async () => {
    act(() => setStateForTests({ settings }));
    const dry = vi.spyOn(api, "dryRunSettings").mockResolvedValue({ would_delete: { audio: 3, transcripts: 12, documents: 0 } });
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ ...settings, transcript_retention_days: 30 });
    render(<RetentionCard />);
    // change 17: nothing to save → quiet "✓ Saved"; an edit makes it the primary Save
    expect(screen.getByRole("button", { name: "✓ Saved" })).toBeDisabled();
    // #71-7: Never is the one on/off control (a switch), same draft and same PUT as the old checkbox
    const nevers = screen.getAllByRole("switch", { name: "Never" });
    expect(nevers).toHaveLength(3);
    expect(nevers.map((n) => n.getAttribute("aria-checked"))).toEqual(["false", "true", "true"]);
    expect(screen.queryAllByRole("checkbox", { name: "Never" })).toHaveLength(0);
    expect(screen.getByLabelText("Transcripts")).toBeDisabled();
    fireEvent.click(nevers[1]); // Transcripts: Never → 30 days
    expect(nevers[1]).toHaveAttribute("aria-checked", "false");
    expect(screen.getByLabelText("Transcripts")).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(dry).toHaveBeenCalledWith({ transcript_retention_days: 30 }));
    const dlg = await screen.findByRole("alertdialog");
    expect(dlg).toHaveTextContent("This will delete 3 audio files and 12 transcripts now. Files in ~/Downloads/whisper-asr are never touched.");
    expect(save).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete & save" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ transcript_retention_days: 30 }));
  });
  it("saves raised windows without a dry run; Never sends null", async () => {
    act(() => setStateForTests({ settings }));
    const dry = vi.spyOn(api, "dryRunSettings");
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ ...settings, audio_retention_days: null });
    render(<RetentionCard />);
    const never = screen.getAllByRole("switch", { name: "Never" })[0];
    fireEvent.click(never);
    expect(never).toHaveAttribute("aria-checked", "true");
    expect(screen.getByLabelText("Audio")).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ audio_retention_days: null }));
    expect(dry).not.toHaveBeenCalled();
  });
});

const S: Settings = {
  audio_retention_days: 7, transcript_retention_days: null, document_retention_days: 90, model_idle_unload_min: 5, default_language: "auto",
  filler_filter: true, quiet_boost: "auto", import_enabled: true, live_default: false, live_latency: "balanced", access_password_set: false,
};

describe("#71-8 each card saves only its own fields", () => {
  it("Retention: its rows, its own Save, and Clear all history as the danger row at the bottom", async () => {
    act(() => setStateForTests({ settings: S }));
    const save = vi.spyOn(api, "saveSettings").mockImplementation(async (p) => ({ ...S, ...p }) as Settings);
    render(<RetentionCard />);
    expect(screen.getByRole("heading", { name: "Retention" })).toBeInTheDocument();
    expect(screen.getAllByRole("switch", { name: "Never" })).toHaveLength(3);
    // nothing of the other cards lives here
    expect(screen.queryByText("Unload when idle")).toBeNull();
    expect(screen.queryByText("Quiet speech")).toBeNull();
    expect(screen.queryByLabelText("Password")).toBeNull();
    const danger = document.querySelector(".sysret > .sysdanger")!;
    expect(danger).not.toBeNull();
    expect(danger).toBe(document.querySelector(".sysret")!.lastElementChild);
    expect(within(danger as HTMLElement).getByText("Clear all history")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Audio"), { target: { value: "14" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0][0]).toEqual({ audio_retention_days: 14 });
  });

  it("Transcription defaults: three switches (role=switch, aria-checked), and the PUT carries only its keys", async () => {
    act(() => setStateForTests({ settings: S }));
    const save = vi.spyOn(api, "saveSettings").mockImplementation(async (p) => ({ ...S, ...p }) as Settings);
    render(<TranscriptionDefaultsCard />);
    expect(screen.getByRole("heading", { name: "Transcription defaults" })).toBeInTheDocument();
    const live = screen.getByRole("switch", { name: "Live transcript by default" });
    const filler = screen.getByRole("switch", { name: "Filter Whisper filler lines" });
    const link = screen.getByRole("switch", { name: "Link import" });
    expect(live).toHaveAttribute("aria-checked", "false");
    expect(filler).toHaveAttribute("aria-checked", "true");
    expect(link).toHaveAttribute("aria-checked", "true");
    // the old checkbox and On/Off pair are gone
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("group", { name: "Live transcript by default" })).toBeNull();
    // no retention rows here
    expect(screen.queryByLabelText("Audio")).toBeNull();
    fireEvent.click(live);
    fireEvent.click(filler);
    expect(live).toHaveAttribute("aria-checked", "true");
    expect(filler).toHaveAttribute("aria-checked", "false");
    fireEvent.click(within(screen.getByRole("group", { name: "Live latency" })).getByRole("button", { name: "Accurate (~8 s)" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0][0]).toEqual({ live_default: true, filler_filter: false, live_latency: "accurate" });
    expect(await screen.findByRole("button", { name: "✓ Saved" })).toBeDisabled();
  });

  it("each card's Save reads \"✓ Saved\" and is disabled while nothing changed (and again after an edit is undone)", () => {
    act(() => setStateForTests({ settings: S }));
    const save = vi.spyOn(api, "saveSettings");
    const { unmount } = render(<TranscriptionDefaultsCard />);
    expect(screen.getByRole("button", { name: "✓ Saved" })).toBeDisabled();
    const filler = screen.getByRole("switch", { name: "Filter Whisper filler lines" });
    fireEvent.click(filler);
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
    fireEvent.click(filler);
    expect(screen.getByRole("button", { name: "✓ Saved" })).toBeDisabled();
    unmount();
    render(<RetentionCard />);
    expect(screen.getByRole("button", { name: "✓ Saved" })).toBeDisabled();
    const audio = screen.getByLabelText("Audio") as HTMLInputElement;
    const was = audio.value;
    fireEvent.change(audio, { target: { value: "14" } });
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
    fireEvent.change(audio, { target: { value: was } });
    expect(screen.getByRole("button", { name: "✓ Saved" })).toBeDisabled();
    expect(save).not.toHaveBeenCalled();
  });

  it("two cards, two drafts: saving one sends nothing of the other and keeps the other's draft", async () => {
    act(() => setStateForTests({ settings: S }));
    const save = vi.spyOn(api, "saveSettings").mockImplementation(async (p) => ({ ...getState().settings!, ...p }) as Settings);
    render(<><RetentionCard /><TranscriptionDefaultsCard /></>);
    fireEvent.click(screen.getByRole("switch", { name: "Link import" }));
    fireEvent.change(screen.getByLabelText("Audio"), { target: { value: "30" } });
    const [retSave, transSave] = screen.getAllByRole("button", { name: "Save" });
    fireEvent.click(retSave);
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0][0]).toEqual({ audio_retention_days: 30 });
    // the Transcription defaults draft survives the other card's save, and nothing says "Changed elsewhere"
    expect(screen.getByRole("switch", { name: "Link import" })).toHaveAttribute("aria-checked", "false");
    expect(screen.queryByText(/Changed elsewhere/)).toBeNull();
    fireEvent.click(transSave);
    await waitFor(() => expect(save).toHaveBeenCalledTimes(2));
    expect(save.mock.calls[1][0]).toEqual({ import_enabled: false });
  });

  it("69a: each card's Changed elsewhere names only its own fields", async () => {
    act(() => setStateForTests({ settings: S }));
    render(<><RetentionCard /><TranscriptionDefaultsCard /></>);
    // both dirty
    fireEvent.change(screen.getByLabelText("Audio"), { target: { value: "14" } });
    fireEvent.click(screen.getByRole("switch", { name: "Link import" }));
    act(() => setStateForTests({ settings: { ...S, document_retention_days: 30, quiet_boost: "off" } }));
    const ret = document.querySelector(".sysret") as HTMLElement;
    const trans = document.querySelector(".systrans") as HTMLElement;
    expect(await within(ret).findByText(/Documents has a new value\. Your edits are kept\./)).toBeInTheDocument();
    expect(await within(trans).findByText(/Quiet speech has a new value\. Your edits are kept\./)).toBeInTheDocument();
    expect(within(ret).queryByText(/Quiet speech/)).toBeNull();
    expect(within(trans).queryByText(/Documents/)).toBeNull();
    expect(within(ret).getByRole("button", { name: /^Reload retention/ })).toBeInTheDocument();
    expect(within(trans).getByRole("button", { name: /^Reload transcription defaults/ })).toBeInTheDocument();
  });
});

it("78-10: Find speakers changed elsewhere is named in Transcription defaults", async () => {
  act(() => setStateForTests({ settings: S }));
  render(<TranscriptionDefaultsCard />);
  fireEvent.click(screen.getByRole("switch", { name: "Link import" }));
  act(() => setStateForTests({ settings: { ...S, speakers_auto: false } }));
  expect(await screen.findByText(/Find speakers has a new value\. Your edits are kept\./)).toBeInTheDocument();
});

describe("#71-8 tiles", () => {
  it("Storage tiles report their key values; Access says On / Off", async () => {
    act(() => setStateForTests({ settings: S }));
    const { rerender } = render(
      <TileReportProvider>
        <SectionLayout
          tab="storage"
          value="retention"
          onSelect={() => {}}
          sections={[
            { id: "retention", content: <RetentionCard /> },
            { id: "transcription", content: <TranscriptionDefaultsCard /> },
            { id: "access", content: <AccessPasswordCard /> },
          ]}
        />
      </TileReportProvider>,
    );
    const tile = (n: string) => screen.getAllByRole("button").find((b) => b.classList.contains("sysd-t") && b.textContent!.startsWith(n))!;
    await waitFor(() => expect(tile("Retention")).toHaveTextContent("audio 7 d · transcripts never"));
    expect(tile("Transcription defaults")).toHaveTextContent("quiet auto · live balanced · speakers on");
    expect(within(tile("Access password")).getByText("Off")).toHaveClass("schip", "off");
    act(() => setStateForTests({ settings: { ...S, access_password_set: true, audio_retention_days: 0, quiet_boost: "always", live_latency: "faster" } }));
    rerender(
      <TileReportProvider>
        <SectionLayout tab="storage" value="retention" onSelect={() => {}} sections={[{ id: "retention", content: <RetentionCard /> }, { id: "transcription", content: <TranscriptionDefaultsCard /> }, { id: "access", content: <AccessPasswordCard /> }]} />
      </TileReportProvider>,
    );
    await waitFor(() => expect(within(tile("Access password")).getByText("On")).toHaveClass("schip", "ok"));
    expect(tile("Retention")).toHaveTextContent("audio 0 d · transcripts never");
    expect(tile("Transcription defaults")).toHaveTextContent("quiet always · live faster");
    act(() => setStateForTests({ settings: { ...S, speakers_auto: false } }));
    await waitFor(() => expect(tile("Transcription defaults")).toHaveTextContent("speakers off"));
  });
});
