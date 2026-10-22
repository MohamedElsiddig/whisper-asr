import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import { audioDeletedNote, deletionSummary } from "../lib/format";
import { lowers, SettingsCard } from "../pages/System";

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

describe("SettingsCard", () => {
  const settings = { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto" as const };
  it("dry-runs a lowered window and confirms before deleting", async () => {
    act(() => setStateForTests({ settings }));
    const dry = vi.spyOn(api, "dryRunSettings").mockResolvedValue({ would_delete: { audio: 3, transcripts: 12, documents: 0 } });
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ ...settings, transcript_retention_days: 30 });
    render(<SettingsCard />);
    // change 17: nothing to save → quiet "✓ Saved"; an edit makes it the primary Save
    expect(screen.getByRole("button", { name: "✓ Saved" })).toBeDisabled();
    const nevers = screen.getAllByRole("checkbox", { name: "Never" });
    expect(nevers).toHaveLength(3);
    expect(nevers[1]).toBeChecked();
    expect(screen.getByLabelText("Transcripts")).toBeDisabled();
    fireEvent.click(nevers[1]); // Transcripts: Never → 30 days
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
    render(<SettingsCard />);
    fireEvent.click(screen.getAllByRole("checkbox", { name: "Never" })[0]);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ audio_retention_days: null }));
    expect(dry).not.toHaveBeenCalled();
  });
});
