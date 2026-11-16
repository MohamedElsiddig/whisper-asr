import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { DocPrompt, Settings } from "../api/types";
import { PromptsCard } from "../components/PromptsCard";
import { SectionLayout, TileReportProvider } from "../components/SystemLayout";
import { SystemPage } from "../pages/System";
import { emitChange } from "./changeFeed";

/** #71-8 (Storage & access) and #71-9 (Text & documents), batch B. Sample data only; fetch answers an empty list. */
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
const panel = () => screen.getByRole("tabpanel");
const tileNames = () => [...panel().querySelectorAll(".sysd-t .sysd-tn")].map((t) => t.textContent);
const SETTINGS = {
  audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto",
  quiet_boost: "auto", live_latency: "balanced", access_password_set: false,
} as Settings;

beforeEach(() => {
  localStorage.clear();
  window.history.replaceState(null, "", "#/");
  vi.stubGlobal("fetch", vi.fn(async () => json([])));
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  act(() => setStateForTests({ settings: null, providers: null }));
});

describe("#71-8 / #71-9 tile sets", () => {
  it("Storage & access is exactly Retention · Transcription defaults · Notes · Access password · API keys; Text & documents exactly Text model · Tone per app · Cloud AI · Prompts", () => {
    act(() => setStateForTests({ settings: SETTINGS }));
    render(<SystemPage />);
    fireEvent.click(screen.getByRole("tab", { name: /^Storage & access/ }));
    expect(tileNames()).toEqual(["Retention", "Transcription defaults", "Notes", "Access password", "API keys"]);
    // one card per section, and no leftovers of the old Settings card
    expect(document.querySelector("#sysd-retention #h-set")).toHaveTextContent("Retention");
    expect(document.querySelector("#sysd-transcription #h-trans")).not.toBeNull();
    expect(document.querySelector("#sysd-access #h-access")).not.toBeNull();
    expect(document.querySelector("#sysd-api-keys #api-keys")).not.toBeNull();
    expect(screen.queryByText("Set per model on each worker")).toBeNull();
    expect(document.querySelector(".iptr")).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: /^Text & documents/ }));
    expect(tileNames()).toEqual(["Text model", "Tone per app", "Cloud AI", "Prompts"]);
    expect(document.querySelector("#h-clean")).toBeNull();
  });

  it("?tab=text lands on Text model, with the Clean up line as its footer", () => {
    window.history.replaceState(null, "", "#/system?tab=text");
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-text");
    expect(within(panel()).getByRole("button", { name: /^Text model/ })).toHaveAttribute("aria-current", "true");
    expect(document.querySelector("#sysd-text-model #tmcard .sysline")).toHaveTextContent("Clean up a finished recording from its Clean up tab · the original is kept.");
  });

  it("the Storage tiles carry their key values", async () => {
    act(() => setStateForTests({ settings: { ...SETTINGS, quiet_boost: "off", live_latency: "accurate", transcript_retention_days: 365 } }));
    window.history.replaceState(null, "", "#/system?tab=storage");
    render(<SystemPage />);
    const tile = (n: RegExp) => within(panel()).getByRole("button", { name: n });
    await waitFor(() => expect(tile(/^Retention/)).toHaveTextContent("audio 7 d · transcripts 365 d"));
    expect(tile(/^Transcription defaults/)).toHaveTextContent("quiet off · live accurate");
    expect(tile(/^Access password/).querySelector(".schip.off")).toHaveTextContent("Off");
  });
});

// ---------------------------------------------------------------- Prompts summary mode (71-9)
const P = (o: Partial<Record<"srs" | "translation", Partial<DocPrompt>>> = {}): DocPrompt[] => [
  { kind: "srs", text: "a".repeat(7009), is_default: true, updated_at: null, locked_suffix: "L", default_changed: false, ...o.srs },
  { kind: "translation", text: "t".repeat(5131), is_default: true, updated_at: null, locked_suffix: "L", default_changed: false, ...o.translation },
];
const row = (name: string) => screen.getByRole("listitem", { name });
/** A row's name and facts; the " · " between them is drawn by `.dots`, so a wrapped line never starts on one. */
const facts = (name: string) => [...row(name).querySelectorAll(".psline .dots > span")].map((x) => x.textContent);

describe("#71-9 Prompts: summary rows, the editor only on Edit", () => {
  it("two rows with state and length; no editor until Edit; Close editor returns to the rows", async () => {
    vi.spyOn(api, "prompts").mockResolvedValue(P({ translation: { is_default: false, updated_at: "2026-11-03T10:00:00Z", text: "my translation" } }));
    render(<PromptsCard />);
    const srs = await screen.findByRole("listitem", { name: "Requirements / Meeting notes" });
    expect(facts("Requirements / Meeting notes")).toEqual(["Requirements / Meeting notes", "default", "7,009 characters"]);
    expect(facts("Translation")).toEqual(["Translation", expect.stringMatching(/^edited .+/), "14 characters"]);
    expect(srs.querySelector(".psline .dots")).not.toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("tablist")).toBeNull();
    // Reset to default only where it applies today (an edited prompt)
    expect(within(srs).queryByRole("button", { name: /Reset/ })).toBeNull();
    expect(within(row("Translation")).getByRole("button", { name: "Reset Translation to default" })).toBeInTheDocument();
    fireEvent.click(within(row("Translation")).getByRole("button", { name: "Edit Translation" }));
    expect(screen.getByRole("tab", { name: "Translation" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByLabelText("Task instructions for Translation")).toHaveValue("my translation");
    fireEvent.click(screen.getByRole("button", { name: "Close editor" }));
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(row("Translation")).toBeInTheDocument();
  });

  it("a draft survives closing the editor and shows the unsaved dot on its row; Save sends it", async () => {
    vi.spyOn(api, "prompts").mockResolvedValue(P());
    const save = vi.spyOn(api, "savePrompt").mockImplementation(async (k, text) => ({ kind: k, text, is_default: false, updated_at: null, locked_suffix: "L" }));
    render(<PromptsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Requirements / Meeting notes" }));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "my rule" } });
    fireEvent.click(screen.getByRole("button", { name: "Close editor" }));
    expect(within(row("Requirements / Meeting notes")).getByLabelText("unsaved changes")).toBeInTheDocument();
    expect(within(row("Translation")).queryByLabelText("unsaved changes")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Edit Requirements / Meeting notes" }));
    expect(screen.getByRole("textbox")).toHaveValue("my rule");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith("srs", "my rule"));
  });

  it("Reset to default from the summary row asks first, then resets that prompt", async () => {
    vi.spyOn(api, "prompts").mockResolvedValue(P({ translation: { is_default: false, text: "mine" } }));
    const reset = vi.spyOn(api, "resetPrompt").mockResolvedValue({ kind: "translation", text: "t", is_default: true, updated_at: null, locked_suffix: "L" });
    render(<PromptsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Reset Translation to default" }));
    const dlg = within(row("Translation")).getByRole("alertdialog");
    expect(reset).not.toHaveBeenCalled();
    fireEvent.click(within(dlg).getByRole("button", { name: "Reset" }));
    await waitFor(() => expect(reset).toHaveBeenCalledWith("translation"));
    await waitFor(() => expect(facts("Translation")[1]).toBe("default"));
  });

  it("Versions sits top right: both kinds in summary mode, only the open prompt while editing", async () => {
    vi.spyOn(api, "prompts").mockResolvedValue(P());
    const versions = vi.spyOn(api, "promptVersions").mockImplementation(async (k) => [{ n: 2, text: `${k} v2`, created_at: "2026-11-02T10:00:00Z", is_current: true }, { n: 1, text: `${k} v1`, created_at: "2026-11-01T10:00:00Z", is_current: false }]);
    const restore = vi.spyOn(api, "restorePrompt").mockResolvedValue({ kind: "translation", text: "translation v1", is_default: false, updated_at: null, locked_suffix: "L" });
    render(<PromptsCard />);
    await screen.findByRole("listitem", { name: "Translation" });
    const head = document.querySelector("#prompts .ch .end") as HTMLElement;
    fireEvent.click(within(head).getByRole("button", { name: /Versions/ }));
    const menu = await screen.findByRole("menu", { name: "Saved versions" });
    await waitFor(() => expect(within(menu).getAllByRole("menuitem")).toHaveLength(4));
    expect(versions).toHaveBeenCalledWith("srs");
    expect(versions).toHaveBeenCalledWith("translation");
    expect(within(menu).getByText("Requirements / Meeting notes")).toBeInTheDocument();
    fireEvent.click(within(menu).getByRole("menuitem", { name: /^Translation v1/ }));
    await waitFor(() => expect(restore).toHaveBeenCalledWith("translation", 1));
    await waitFor(() => expect(facts("Translation")[1]).toMatch(/^edited/));
    // editing: Versions is the open prompt's only
    versions.mockClear();
    fireEvent.click(screen.getByRole("button", { name: "Edit Requirements / Meeting notes" }));
    fireEvent.click(within(head).getByRole("button", { name: /Versions/ }));
    await waitFor(() => expect(within(screen.getByRole("menu")).getAllByRole("menuitem")).toHaveLength(2));
    expect(versions).toHaveBeenCalledTimes(1);
    expect(versions).toHaveBeenCalledWith("srs");
  });

  it("the new-default banner shows on its summary row", async () => {
    vi.spyOn(api, "prompts").mockResolvedValue(P({ srs: { is_default: false, text: "mine", default_changed: true, default_text: "new" } }));
    const reset = vi.spyOn(api, "resetPrompt").mockResolvedValue({ kind: "srs", text: "new", is_default: true, updated_at: null, locked_suffix: "L" });
    render(<PromptsCard />);
    const r = await screen.findByRole("listitem", { name: "Requirements / Meeting notes" });
    expect(within(r).getByText("A new default is available · Requirements / Meeting notes")).toBeInTheDocument();
    fireEvent.click(within(r).getByRole("button", { name: "Use new default" }));
    await waitFor(() => expect(reset).toHaveBeenCalledWith("srs"));
  });

  it("69a in summary mode: a closed draft that clashes is named, Reload drops it", async () => {
    vi.spyOn(api, "prompts").mockResolvedValueOnce(P({ srs: { text: "old" } })).mockResolvedValue(P({ srs: { text: "new rule" } }));
    render(<PromptsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Requirements / Meeting notes" }));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "mine" } });
    fireEvent.click(screen.getByRole("button", { name: "Close editor" }));
    emitChange("prompts");
    expect(await screen.findByText(/Requirements \/ Meeting notes has a new value\. Save keeps your Requirements \/ Meeting notes; Reload shows theirs\./)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Reload the Requirements/ }));
    expect(within(row("Requirements / Meeting notes")).queryByLabelText("unsaved changes")).toBeNull();
    expect(row("Requirements / Meeting notes")).toHaveTextContent("8 characters");
  });

  it("a failed load is the red strip with Try again; the tile says Couldn't load, then Default / Edited", async () => {
    const get = vi.spyOn(api, "prompts").mockRejectedValueOnce(new Error("boom")).mockResolvedValue(P({ srs: { is_default: false } }));
    render(
      <TileReportProvider>
        <SectionLayout tab="text" value="prompts" onSelect={() => {}} sections={[{ id: "prompts", content: <PromptsCard /> }]} />
      </TileReportProvider>,
    );
    const tile = () => document.querySelector(".sysd-t") as HTMLElement;
    const strip = await screen.findByRole("alert");
    expect(strip).toHaveClass("serr");
    expect(strip).toHaveTextContent("Couldn't load prompts: boom");
    await waitFor(() => expect(tile().querySelector(".schip.bad")).toHaveTextContent("Couldn't load"));
    fireEvent.click(within(strip).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(tile().querySelector(".schip.off")).toHaveTextContent("Edited"));
    expect(tile()).toHaveTextContent("Requirements · Translation");
    expect(get).toHaveBeenCalledTimes(2);
  });
});
