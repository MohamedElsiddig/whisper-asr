/**
 * #75-3 A and #75-2 (owner-approved 10 Nov; P8.1 item 4): the Assistant section (System → Machines & models, its
 * own tile after Dictation; one card, one Save) and the Dictation card's fourth shortcut row "Ask assistant ⌃⌥A".
 * Contract: docs/API-CONTRACT.md "P8.1 — Assistant key". No network: `api.*` is mocked.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { AssistantView, DictateAction, DictateInfo, HostInfo, Provider, TextModelState } from "../api/types";
import { AssistantCard } from "../components/AssistantCard";
import { DictationCard } from "../components/DictationCard";
import { TileReportProvider, useTileReports } from "../components/SystemLayout";
import { CHORD_CLASH } from "../lib/dictate";

// ---------------------------------------------------------------- the Assistant section
const none = { available: false, model: null, voice: null, reason: "no_voice" };
const VIEW = (o: Partial<AssistantView> = {}): AssistantView => ({
  settings: { enabled: true, speak_answers: false, confirm_long_min: 30, documents: "confirm" },
  model: { name: "sample-7b-instruct", engine: "local", cloud: false, ready: true, reason: null },
  speech: { en: none, ar: none },
  commands: [
    ["summarise", "Summarise my last recording", "لخّص آخر تسجيل"], ["ask", "What did I say about the budget?", "ماذا قلت عن الميزانية؟"],
    ["copy_transcript", "Copy my last transcript", "انسخ آخر تفريغ"], ["translate_transcript", "Translate my last dictation to Arabic", "ترجم آخر إملاء إلى الإنجليزية"],
    ["documents", "Generate the documents for my last recording", "أنشئ المستندات لآخر تسجيل"], ["open", "Open my last recording", "افتح آخر تسجيل"],
    ["record", "Start recording", "ابدأ التسجيل"], ["speak", "Read it aloud", "اقرأها بصوت عالٍ"],
    ["status", "Is the worker online?", "هل العامل متصل؟"], ["help", "What can you do?", "ماذا تستطيع أن تفعل؟"],
  ].map(([intent, en, ar]) => ({ intent, en, ar })),
  ...o,
});
const TM = (o: Partial<TextModelState> = {}) => ({ source: "lmstudio", model: "sample-7b-instruct", provider_id: null, ready: true, ...o }) as TextModelState;
const INFO = (o: Partial<DictateInfo> = {}) => ({ platform: "darwin", shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T", assistant: "Ctrl+Alt+A" }, ...o }) as DictateInfo;

let reports: ReturnType<typeof useTileReports> = {};
function Spy() {
  reports = useTileReports();
  return null;
}
function mountCard(o: { view?: AssistantView | Error; tm?: TextModelState; host?: "darwin" | "linux"; info?: DictateInfo; providers?: Provider[] } = {}) {
  act(() => setStateForTests({ host: { platform: o.host ?? "darwin" } as never, providers: o.providers ?? null }));
  const get = vi.spyOn(api, "assistantSettings").mockImplementation(async () => {
    if (o.view instanceof Error) throw o.view;
    return o.view ?? VIEW();
  });
  const put = vi.spyOn(api, "saveAssistantSettings").mockImplementation(async (s) => VIEW({ settings: s }));
  vi.spyOn(api, "textModel").mockResolvedValue(o.tm ?? TM());
  vi.spyOn(api, "dictate").mockResolvedValue(o.info ?? INFO());
  const view = render(
    <TileReportProvider>
      <AssistantCard />
      <Spy />
    </TileReportProvider>,
  );
  return { get, put, ...view };
}
const flush = async (n = 6) => {
  for (let k = 0; k < n; k++) await act(async () => { await Promise.resolve(); });
};
const card = () => document.querySelector("section.asst") as HTMLElement;
const row = (label: string) => {
  const dt = [...card().querySelectorAll(".kv dt")].find((d) => d.textContent === label);
  return dt?.nextElementSibling as HTMLElement | undefined;
};

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("#75-3 A the Assistant section", () => {
  it("header, Save disabled 'No changes', and the rows in order", async () => {
    mountCard();
    await flush();
    expect(within(card()).getByRole("heading", { name: "Assistant" })).toBeInTheDocument();
    expect(card().querySelector(".ch .note")).toHaveTextContent("ask about your recordings with ⌃⌥A");
    const save = within(card()).getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    expect(save).toHaveAttribute("title", "No changes");
    expect([...card().querySelectorAll(".kv > dt")].map((d) => d.textContent)).toEqual(["Assistant", "Model", "Read answers aloud", "Long summaries", "Documents by voice", "What you can ask"]);
    expect(within(row("Assistant")!).getByRole("switch", { name: "Assistant" })).toHaveAttribute("aria-checked", "true");
    expect(row("Assistant")).toHaveTextContent("⌃⌥A on Mac · Meta+Alt+A on Linux");
  });

  it("Model (local): the model, its source, nothing leaves; a link to Text model", async () => {
    mountCard();
    await flush();
    const m = row("Model")!;
    expect(within(m).getByText("sample-7b-instruct")).toHaveClass("pill", "ok");
    expect(m).toHaveTextContent("LM Studio · the Text model · nothing leaves this machine");
    expect(within(m).getByRole("link", { name: "Text model" })).toHaveAttribute("href", "#/system?tab=text");
    expect(within(m).queryByRole("note")).toBeNull();
  });

  it("Model (cloud, owner A2): ☁ Cloud, the provider and model, and the Text model's own note", async () => {
    mountCard({
      view: VIEW({ model: { name: "sample-cloud-model", engine: "cloud", cloud: true, ready: true, reason: null } }),
      tm: TM({ source: "cloud", model: "sample-cloud-model", provider_id: "p-go" }),
      providers: [{ id: "p-go", label: "OpenCode Go" } as Provider],
    });
    await flush();
    const m = row("Model")!;
    expect(within(m).getByText("Cloud")).toHaveClass("pill", "warn");
    expect(m).toHaveTextContent("OpenCode Go · sample-cloud-model — the Text model");
    const note = within(m).getByRole("note");
    expect(note).toHaveClass("tmwarn");
    expect(note).toHaveTextContent("The transcript text leaves this machine");
    expect(note).toHaveTextContent("Summaries and answers send the matching transcript lines to OpenCode Go. Audio stays here. Open, copy, status and help never use the model.");
    await waitFor(() => expect(reports.assistant).toEqual({ tone: "warn", word: "Cloud model", value: "⌃⌥A · OpenCode Go" }));
  });

  it("Model (none): No text model, what still works, Set up in Text model; the tile says so", async () => {
    mountCard({ view: VIEW({ model: { name: null, engine: null, cloud: false, ready: false, reason: "no model" } }) });
    await flush();
    const m = row("Model")!;
    expect(within(m).getByText("No text model")).toHaveClass("pill", "warn");
    expect(m).toHaveTextContent("open, copy, status and help still work · summaries and questions need one");
    expect(within(m).getByRole("link", { name: "Set up in Text model" })).toBeInTheDocument();
    await waitFor(() => expect(reports.assistant).toEqual({ tone: "warn", word: "No text model", value: "open, copy, status only" }));
  });

  it("the tile: ● On · ⌃⌥A · model; Linux names Meta+Alt+A", async () => {
    mountCard();
    await flush();
    await waitFor(() => expect(reports.assistant).toEqual({ tone: "ok", word: "On", value: "⌃⌥A · sample-7b-instruct" }));
    vi.restoreAllMocks();
    document.body.innerHTML = "";
    mountCard({ host: "linux", info: INFO({ platform: "linux", shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", assistant: "Meta+Alt+A" } }) });
    await flush();
    await waitFor(() => expect(reports.assistant).toEqual({ tone: "ok", word: "On", value: "Meta+Alt+A · sample-7b-instruct" }));
  });

  it("Read answers aloud (A9): disabled with no voice, the reason as text, a link to Voices; clicking does nothing", async () => {
    mountCard();
    await flush();
    const r = row("Read answers aloud")!;
    const sw = within(r).getByRole("switch", { name: "Read answers aloud" });
    expect(sw).toHaveAttribute("aria-disabled", "true");
    expect(sw).toHaveAttribute("aria-checked", "false");
    expect(r).toHaveTextContent("No voice installed — download one in Voices");
    expect(within(r).getByRole("link", { name: "download one in Voices" })).toHaveAttribute("href", "#/system?tab=machine&sec=voices");
    fireEvent.click(sw);
    expect(within(card()).getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("with Paradee only: the switch works and says Arabic answers stay text", async () => {
    mountCard({ view: VIEW({ speech: { en: { available: true, model: "paradee", voice: "v", reason: null }, ar: none } }) });
    await flush();
    const r = row("Read answers aloud")!;
    expect(r).toHaveTextContent("English: Paradee · Arabic: no voice — Arabic answers stay text");
    const sw = within(r).getByRole("switch", { name: "Read answers aloud" });
    expect(sw).not.toHaveAttribute("aria-disabled");
    fireEvent.click(sw);
    expect(sw).toHaveAttribute("aria-checked", "true");
    expect(card().querySelector(".asst-msg")).toHaveTextContent("1 change");
  });

  it("the companion offline: says so instead of 'no voice installed'", async () => {
    mountCard({ view: VIEW({ speech: { en: { ...none, reason: "companion_offline" }, ar: none } }) });
    await flush();
    expect(row("Read answers aloud")).toHaveTextContent("The voice companion isn't running — see Voices");
  });

  it("Long summaries: 5–240 whole minutes; a bad value blocks Save and says why", async () => {
    mountCard();
    await flush();
    const box = within(row("Long summaries")!).getByRole("spinbutton", { name: "Long summaries" });
    expect(box).toHaveValue(30);
    expect(row("Long summaries")).toHaveTextContent("Ask first above");
    expect(row("Long summaries")).toHaveTextContent("about 1 minute per 20 minutes on the local model");
    fireEvent.change(box, { target: { value: "300" } });
    expect(box).toHaveAttribute("aria-invalid", "true");
    expect(within(row("Long summaries")!).getByRole("alert")).toHaveTextContent("Between 5 and 240 minutes.");
    expect(within(card()).getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(box, { target: { value: "45" } });
    expect(within(card()).getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("Documents by voice: Ask first / Off; Off changes the hint and the table's note", async () => {
    mountCard();
    await flush();
    const sel = within(row("Documents by voice")!).getByRole("combobox", { name: "Documents by voice" }) as HTMLSelectElement;
    expect([...sel.options].map((o) => o.text)).toEqual(["Ask first", "Off"]);
    expect(row("Documents by voice")).toHaveTextContent("always names the provider — it may be a paid cloud call");
    fireEvent.change(sel, { target: { value: "off" } });
    expect(row("Documents by voice")).toHaveTextContent("“make meeting notes” is refused — generate documents in the console");
    const docRow = [...card().querySelectorAll(".asst-cmds tbody tr")].find((t) => t.querySelector("th")?.textContent === "Documents")!;
    expect(docRow.querySelector(".n")).toHaveTextContent("off");
  });

  it("What you can ask: the server's ten commands, EN and AR (RTL), the v1 limits; the disclosure toggles", async () => {
    mountCard();
    await flush();
    const disc = within(row("What you can ask")!).getByRole("button", { name: /10 commands, English and Arabic/ });
    expect(disc).toHaveAttribute("aria-expanded", "true");
    const rows = [...card().querySelectorAll(".asst-cmds tbody tr")];
    expect(rows.map((r) => r.querySelector("th")!.textContent)).toEqual(["Summarise", "Ask", "Copy", "Translate", "Documents", "Open", "Record", "Read aloud", "Status", "Help"]);
    expect(rows[0]).toHaveTextContent("“Summarise my last recording”");
    expect(rows[0].querySelector("td.ar")).toHaveAttribute("dir", "rtl");
    expect(rows[0].querySelector(".n")).toHaveTextContent("asks first above 30 min");
    expect(row("What you can ask")).toHaveTextContent("Not in v1: sending, deleting, changing settings and general questions — the assistant says “I can't do that”.");
    fireEvent.click(disc);
    expect(disc).toHaveAttribute("aria-expanded", "false");
    expect(card().querySelector(".asst-cmds")).toBeNull();
  });

  it("an older backend without `commands`: the plan's ten", async () => {
    mountCard({ view: VIEW({ commands: [] }) });
    await flush();
    expect(card().querySelectorAll(".asst-cmds tbody tr")).toHaveLength(10);
  });

  it("Off: the other rows hide, the sentence says the key is hidden; Save sends exactly the four fields", async () => {
    const { put } = mountCard();
    await flush();
    fireEvent.click(within(row("Assistant")!).getByRole("switch", { name: "Assistant" }));
    expect([...card().querySelectorAll(".kv > dt")].map((d) => d.textContent)).toEqual(["Assistant"]);
    expect(row("Assistant")).toHaveTextContent("the ⌃⌥A key is hidden on Mac and Linux · history keeps past answers");
    expect(card().querySelector(".asst-msg")).toHaveTextContent("1 change");
    fireEvent.click(within(card()).getByRole("button", { name: "Save" }));
    await flush();
    expect(put).toHaveBeenCalledWith({ enabled: false, speak_answers: false, confirm_long_min: 30, documents: "confirm" });
    expect(within(card()).getByRole("status")).toHaveTextContent("✓ Saved");
    await waitFor(() => expect(reports.assistant).toEqual({ tone: "off", word: "Off", value: "⌃⌥A hidden" }));
  });

  it("Cancel restores the saved values", async () => {
    mountCard();
    await flush();
    const box = within(row("Long summaries")!).getByRole("spinbutton");
    fireEvent.change(box, { target: { value: "60" } });
    fireEvent.click(within(card()).getByRole("button", { name: "Cancel" }));
    expect(box).toHaveValue(30);
    expect(within(card()).getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("a refused save says why and keeps the draft", async () => {
    const { put } = mountCard();
    await flush();
    put.mockRejectedValueOnce(new ApiError(422, "bad", "confirm_long_min must be a whole number from 5 to 240", { code: "bad_request" }));
    fireEvent.change(within(row("Long summaries")!).getByRole("spinbutton"), { target: { value: "45" } });
    fireEvent.click(within(card()).getByRole("button", { name: "Save" }));
    await flush();
    expect(within(card()).getByRole("alert")).toHaveTextContent("Couldn't save: confirm_long_min must be a whole number from 5 to 240.");
    expect(within(row("Long summaries")!).getByRole("spinbutton")).toHaveValue(45);
  });

  it("loading: skeleton and a loading tile; error: Try again and Couldn't load", async () => {
    act(() => setStateForTests({ host: { platform: "darwin" } as never }));
    vi.spyOn(api, "assistantSettings").mockImplementation(() => new Promise(() => {}));
    vi.spyOn(api, "textModel").mockResolvedValue(TM());
    vi.spyOn(api, "dictate").mockResolvedValue(INFO());
    render(<TileReportProvider><AssistantCard /><Spy /></TileReportProvider>);
    await flush();
    expect(card()).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Loading the Assistant settings…")).toBeInTheDocument();
    expect(reports.assistant).toEqual({ loading: true });
  });

  it("couldn't load: the error strip with Try again", async () => {
    const { get } = mountCard({ view: new Error("the app didn't answer (502)") });
    await flush();
    expect(within(card()).getByRole("alert")).toHaveTextContent("Couldn't load the Assistant settings: the app didn't answer (502).");
    await waitFor(() => expect(reports.assistant).toEqual({ tone: "bad", word: "Couldn't load" }));
    get.mockResolvedValue(VIEW());
    fireEvent.click(within(card()).getByRole("button", { name: "Try again" }));
    await flush();
    expect(within(card()).getByRole("button", { name: "Save" })).toBeInTheDocument();
  });

  it("an unreadable answer is an error, not a blank card", async () => {
    mountCard({ view: { nope: true } as never });
    await flush();
    expect(within(card()).getByRole("alert")).toHaveTextContent("the app sent an answer this page can't read");
  });
});

// ---------------------------------------------------------------- #75-2 the Dictation card's fourth row
const base = (o: Partial<DictateInfo> = {}): DictateInfo => ({
  platform: "darwin",
  helper: { online: true },
  installed: true,
  version: "0.1.0",
  running: true,
  autostart: true,
  shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E", assistant: "Ctrl+Alt+A" },
  kde_ok: false,
  kde_settings: false,
  app_url: "http://127.0.0.1:9000",
  translate_target: "en",
  shortcut_mode: "toggle",
  hold_available: true,
  chords_owned: "app",
  permissions: { microphone: "granted", accessibility: "granted", input_monitoring: "not_needed" },
  cleanup: { mode: "on", style: "light", timeout_sec: 15 },
  assistant: { enabled: true },
  action: null,
  ...o,
});
const linux = (o: Partial<DictateInfo> = {}) =>
  base({ platform: "linux", shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", edit: "Meta+Alt+E", assistant: "Meta+Alt+A" }, kde_ok: true, kde_settings: true, permissions: null, chords_owned: "kde", ...o });

function mountDict(seq: DictateInfo[], o: { detail?: DictateAction[] } = {}) {
  const platform = seq[0].platform === "linux" ? "linux" : "darwin";
  act(() => setStateForTests({ host: ({ platform } as unknown) as HostInfo }));
  let i = 0;
  vi.spyOn(api, "dictate").mockImplementation(async () => seq[Math.min(i++, seq.length - 1)]);
  const post = vi.spyOn(api, "dictateAction").mockResolvedValue({ id: "a1" });
  const dseq = o.detail ?? [];
  let d = 0;
  vi.spyOn(api, "dictateActionStatus").mockImplementation(async (id: string) => {
    if (!dseq.length) throw new Error("none");
    return { ...dseq[Math.min(d++, dseq.length - 1)], id };
  });
  vi.spyOn(api, "textModel").mockResolvedValue(TM());
  const view = render(<DictationCard />);
  return { post, ...view };
}
const dd = (label: string) => {
  const dt = [...document.querySelectorAll(".dict .kv dt")].find((x) => x.textContent === label);
  return dt?.nextElementSibling as HTMLElement | undefined;
};
const record = (rowName: string, ev: Partial<KeyboardEvent> & { key: string }) => {
  fireEvent.click(within(dd(rowName)!).getByRole("button", { name: "Change" }));
  const box = screen.getByRole("button", { name: new RegExp(`Recording the ${rowName.replace(/[→]/g, ".")} shortcut`) });
  fireEvent.keyDown(box, ev);
};

describe("#75-2 the Ask assistant row", () => {
  it("Mac: after Edit selection, ⌃⌥A, Change, the hint; Uninstall says four shortcuts", async () => {
    mountDict([base()]);
    await flush();
    const labels = [...document.querySelectorAll(".dict .kv:not(.dict-rm) dt")].map((d) => d.textContent);
    expect(labels.slice(0, 4)).toEqual(["Dictate", "Translate → English", "Edit selection", "Ask assistant"]);
    const r = dd("Ask assistant")!;
    expect(within(r).getByText("⌃⌥A")).toHaveClass("pill", "model");
    expect(within(r).getByRole("button", { name: "Change" })).toBeEnabled();
    expect(within(r).getByText("Press, ask about your recordings")).toHaveClass("rowhint");
    expect(document.querySelector(".dict-rm")).toHaveTextContent("Removes the app, its login item and the four shortcuts. Your settings are kept unless you tick the box.");
  });

  it("no Accessibility warning on this row (nothing is pasted)", async () => {
    mountDict([base({ permissions: { microphone: "granted", accessibility: "denied" } })]);
    await flush();
    expect(within(dd("Ask assistant")!).getByText("Press, ask about your recordings")).not.toHaveClass("warn");
  });

  it("Linux: Meta+Alt+A; Uninstall says four shortcuts", async () => {
    mountDict([linux()]);
    await flush();
    expect(within(dd("Ask assistant")!).getByText("Meta+Alt+A")).toBeInTheDocument();
    expect(document.querySelector(".dict-rm")).toHaveTextContent("Removes the app, its menu entry, the four shortcuts and autostart.");
  });

  it("the assistant off: the row is hidden (the key still counts for Uninstall)", async () => {
    mountDict([base({ assistant: { enabled: false } })]);
    await flush();
    expect(dd("Ask assistant")).toBeUndefined();
    expect(document.querySelector(".dict-rm")).toHaveTextContent("the four shortcuts");
  });

  it("an older app (no shortcuts.assistant): no fourth row, three shortcuts", async () => {
    mountDict([base({ shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E" } })]);
    await flush();
    expect(dd("Ask assistant")).toBeUndefined();
    expect(document.querySelector(".dict-rm")).toHaveTextContent("the three shortcuts");
  });

  it("assistant without edit: two + one = three shortcuts", async () => {
    mountDict([base({ shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T", assistant: "Ctrl+Alt+A" } })]);
    await flush();
    expect(dd("Edit selection")).toBeUndefined();
    expect(dd("Ask assistant")).toBeDefined();
    expect(document.querySelector(".dict-rm")).toHaveTextContent("the three shortcuts");
  });

  it("published but empty: Not set, Change offered", async () => {
    mountDict([base({ shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E", assistant: null } })]);
    await flush();
    expect(within(dd("Ask assistant")!).getByText("Not set")).toBeInTheDocument();
    expect(within(dd("Ask assistant")!).getByRole("button", { name: "Change" })).toBeEnabled();
  });

  it("a #59 single key shows as on the other rows", async () => {
    mountDict([base({ shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E", assistant: "RightMeta" } })]);
    await flush();
    expect(within(dd("Ask assistant")!).getByText("Right ⌘")).toBeInTheDocument();
  });
});

describe("#75-2 recorder, Apply and the four-key clash", () => {
  it("record → Apply sends all four with the new assistant chord", async () => {
    const { post } = mountDict([base()], { detail: [{ id: "a1", action: "dictate_set_shortcuts", status: "done", steps: [], error: null }] });
    await flush();
    record("Ask assistant", { key: "˚", code: "KeyK", ctrlKey: true, altKey: true });
    expect(within(dd("Ask assistant")!).getByText("⌃⌥K")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "set_shortcuts", shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E", assistant: "Ctrl+Alt+K" } });
  });

  it("the assistant chord may not be Edit's: the clash line, no request", async () => {
    const { post } = mountDict([base()]);
    await flush();
    record("Ask assistant", { key: "´", code: "KeyE", ctrlKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(CHORD_CLASH);
  });

  it("Edit may not take the assistant chord; changing Dictate keeps the edit and assistant chords", async () => {
    const { post } = mountDict([base()]);
    await flush();
    record("Edit selection", { key: "å", code: "KeyA", ctrlKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(CHORD_CLASH);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    record("Dictate", { key: "˚", code: "KeyK", ctrlKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "set_shortcuts", shortcuts: { dictate: "Ctrl+Alt+K", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E", assistant: "Ctrl+Alt+A" } });
  });

  it("the assistant off: its stored chord still rides along so a save keeps it", async () => {
    const { post } = mountDict([base({ assistant: { enabled: false } })]);
    await flush();
    record("Dictate", { key: "˚", code: "KeyK", ctrlKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "set_shortcuts", shortcuts: { dictate: "Ctrl+Alt+K", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E", assistant: "Ctrl+Alt+A" } });
  });

  it("Linux: record Meta+Alt+Q on the assistant row and Apply", async () => {
    const { post } = mountDict([linux()]);
    await flush();
    record("Ask assistant", { key: "q", metaKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "set_shortcuts", shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", edit: "Meta+Alt+E", assistant: "Meta+Alt+Q" } });
  });
});

describe("#75-2 Enable dictation (repair) keeps four", () => {
  it("passes the assistant chord too", async () => {
    const { post } = mountDict([linux({ running: false })]);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "enable", shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", edit: "Meta+Alt+E", assistant: "Meta+Alt+A" } });
  });

  it("a stored assistant chord that clashes with Dictate: the clash on both rows, no request", async () => {
    const { post } = mountDict([linux({ running: false, shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", edit: "Meta+Alt+E", assistant: "Meta+Alt+D" } })]);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();
    expect(post).not.toHaveBeenCalled();
    expect(within(dd("Dictate")!).getByRole("alert")).toHaveTextContent(CHORD_CLASH);
    expect(within(dd("Ask assistant")!).getByRole("alert")).toHaveTextContent(CHORD_CLASH);
  });

  it("a helper whose `chords` predates the assistant still reads shortcuts.assistant", async () => {
    const { post } = mountDict([linux({ running: false, chords: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", edit: "Meta+Alt+E" } })]);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "enable", shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", edit: "Meta+Alt+E", assistant: "Meta+Alt+A" } });
  });
});
