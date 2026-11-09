import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Health, HostInfo, Settings, WorkerInfo } from "../api/types";
import { DictationCard } from "../components/DictationCard";
import { HomeAssistantCard } from "../components/HomeAssistant";
import { ModelsCard } from "../components/Models";
import { ProvidersCard } from "../components/ProvidersCard";
import { AccessPasswordCard, RetentionCard, TranscriptionDefaultsCard } from "../components/StorageCards";
import { SystemSectionPicker } from "../components/SystemLayout";
import { ThisMachineCard } from "../components/ThisMachine";
import { WorkersCard } from "../components/Workers";
import { useSystemCrumb } from "../lib/systemSections";
import { SystemPage } from "../pages/System";

/**
 * #71 phase 3: one switch (71-7), one empty / error / loading pattern (71-11) and the phone section picker (71-10).
 * Sample data only; nothing reaches a backend (fetch answers an empty list unless a test says otherwise).
 */
const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const go = (hash: string) => window.history.replaceState(null, "", hash);
const panel = () => screen.getByRole("tabpanel");
const tile = (name: RegExp) => within(panel()).getByRole("button", { name });
const openSections = () => [...panel().querySelectorAll(".sysd-sec:not([hidden])")].map((s) => s.id);

const host = (platform: HostInfo["platform"]): HostInfo => ({
  helper: { online: true, last_seen: null }, os: platform === "darwin" ? "macOS 27.2" : "Linux", chip: "Apple M5 Max", memory_bytes: 36 * 1024 ** 3, platform,
  lmstudio: { found: true, path: null }, models: [], existing_env: null, gpu: null, mode: "full",
  worker: { state: "ready", detail: null, worker_id: "wk_mac" }, action: null,
});
const worker = (o: Partial<WorkerInfo> = {}): WorkerInfo => ({
  id: "wk_mac", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: null, model: null,
  is_default: true, enabled: true, builtin: true, status: "ready", device: null, model_line: null, latency_ms: 1, last_seen_at: null, ...o,
});
const SETTINGS = { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto" } as Settings;

function Crumb() {
  return <output data-testid="crumb">{useSystemCrumb() ?? "none"}</output>;
}

beforeEach(() => {
  localStorage.clear();
  go("#/");
  vi.stubGlobal("fetch", vi.fn(async () => json([])));
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  act(() =>
    setStateForTests({
      workers: null, workersError: null, host: null, hostStatus: "loading", hostError: null, health: null, healthError: null,
      settings: null, settingsError: null, providers: null, providersError: null,
    }),
  );
});

describe("#71-7 one on/off control", () => {
  it("disabled radio/switch labels read --faint only under #p-system; the global 55 % rule stays for other pages", () => {
    expect(css).toContain(".radio input:disabled + span { opacity: .55; }");
    expect(css).toContain("#p-system .radio input:disabled + span { opacity: 1; color: var(--faint); }");
    expect(css).toContain("#p-system .lswitch:disabled > :not(.ltrack) { color: var(--faint); }");
    // no unscoped override of the global rule
    expect(css.match(/^\.radio input:disabled \+ span \{[^}]*\}/gm)).toEqual([".radio input:disabled + span { opacity: .55; }"]);
  });

  it("every switch row is 44 px tall on a phone (System only)", () => {
    expect(css).toMatch(/@media \(max-width: 700px\) \{\n {2}#p-system \.lswitch \{ min-height: 44px; \}\n\}/);
  });

  it("Retention's Never controls are switches; toggling one keeps the draft and the PUT unchanged", async () => {
    act(() => setStateForTests({ settings: SETTINGS }));
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ ...SETTINGS, document_retention_days: 30 });
    // the dry run finds something to delete, so Save asks first (with nothing to delete it saves straight away)
    const dry = vi.spyOn(api, "dryRunSettings").mockResolvedValue({ would_delete: { audio: 0, transcripts: 0, documents: 2 } });
    render(<RetentionCard />);
    const nevers = screen.getAllByRole("switch", { name: "Never" });
    expect(nevers).toHaveLength(3);
    expect(nevers[2]).toHaveAttribute("aria-checked", "true");
    expect(screen.getByLabelText("Documents")).toBeDisabled();
    fireEvent.click(nevers[2]);
    expect(nevers[2]).toHaveAttribute("aria-checked", "false");
    expect(screen.getByLabelText("Documents")).toHaveValue(30);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    // lowering "never" to 30 days is a shrink: the dry run asks first, then the same one-field PUT
    fireEvent.click(await screen.findByRole("button", { name: "Delete & save" }));
    expect(dry).toHaveBeenCalledWith({ document_retention_days: 30 });
    await waitFor(() => expect(save).toHaveBeenCalledWith({ document_retention_days: 30 }));
    expect(save).toHaveBeenCalledTimes(1);
  });

  it("no on/off checkbox is left on the Storage cards", () => {
    act(() => setStateForTests({ settings: SETTINGS }));
    render(<><RetentionCard /><TranscriptionDefaultsCard /><AccessPasswordCard /></>);
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
    expect(screen.getAllByRole("switch").length).toBeGreaterThanOrEqual(6);
  });
});

describe("#71-11 Workers with only the local row", () => {
  it("shows the dashed 'Add another machine or a cloud service' row with the Add worker button", () => {
    act(() => setStateForTests({ workers: [worker()], routing: { fallback: "next_ready" }, host: host("darwin"), hostStatus: "ok" }));
    render(<WorkersCard />);
    const row = document.querySelector("#workers li.wempty") as HTMLElement;
    expect(row).not.toBeNull();
    expect(row).toHaveTextContent("Add another machine or a cloud service");
    expect(row).toHaveTextContent("A second worker takes jobs when this Mac is busy or offline.");
    expect(within(row).getByRole("button", { name: /Add worker/ })).toBeInTheDocument();
  });

  it("with a second worker the plain Add row comes back", () => {
    act(() => setStateForTests({ workers: [worker(), worker({ id: "w2", name: "GPU box", kind: "openai_compatible", builtin: false, is_default: false })], routing: { fallback: "next_ready" } }));
    render(<WorkersCard />);
    expect(document.querySelector("#workers li.wempty")).toBeNull();
    expect(screen.queryByText("Add another machine or a cloud service")).toBeNull();
    expect(screen.getByRole("button", { name: /Add worker/ })).toBeInTheDocument();
  });

  it("the dashed row is styled in the Workers card only", () => {
    expect(css).toMatch(/#workers \.wlist > li\.wempty \{[^}]*border: 1px dashed var\(--border-strong\)/);
  });
});

describe("#71-11 skeletons and error strips", () => {
  it("every skeleton on the page is announced busy", () => {
    act(() => setStateForTests({ host: host("darwin"), hostStatus: "ok" }));
    render(<SystemPage />);
    const sk = [...document.querySelectorAll("#p-system .sysskel")];
    expect(sk.length).toBeGreaterThanOrEqual(5);
    for (const s of sk) expect(s).toHaveAttribute("aria-busy", "true");
    // no bare text loader is left in a System card
    expect(screen.queryByText(/^Loading settings…$/, { selector: ":not(.sr)" })).toBeNull();
    expect(document.querySelector("#p-system .hint[aria-busy]")).toBeNull();
    expect(document.querySelector("#p-system .muted[aria-busy]")).toBeNull();
  });

  it("This machine: Try again re-reads the host", async () => {
    const hostCall = vi.spyOn(api, "host").mockResolvedValue(host("darwin"));
    act(() => setStateForTests({ host: null, hostStatus: "error", hostError: "boom" }));
    render(<ThisMachineCard />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveClass("serr");
    expect(alert).toHaveTextContent("Couldn't read this machine: boom");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(hostCall).toHaveBeenCalled());
  });

  it("Home Assistant: a failed read is the error strip; Try again reads the listeners again", async () => {
    let wy = 0;
    vi.stubGlobal("fetch", vi.fn(async (u: RequestInfo | URL) => {
      const url = String(u);
      if (url.startsWith("/api/wyoming") && !url.includes("/network")) return wy++, json({ error: "boom", detail: "boom" }, 500);
      return json({ error: "nope" }, 500);
    }));
    render(<HomeAssistantCard proxySlot={null} />);
    const strip = await screen.findByText("Couldn't read the listeners.");
    const alert = strip.closest(".serr") as HTMLElement;
    expect(alert).toHaveAttribute("role", "alert");
    const before = wy;
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(wy).toBeGreaterThan(before));
  });

  it("Documents: Try again re-reads the providers", async () => {
    const prov = vi.spyOn(api, "providers").mockResolvedValue([]);
    act(() => setStateForTests({ providers: null, providersError: "boom" }));
    render(<ProvidersCard />);
    fireEvent.click(within(screen.getByRole("alert")).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(prov).toHaveBeenCalled());
  });

  it("Storage cards: a failed settings read is the error strip; Try again reads the settings", async () => {
    const get = vi.spyOn(api, "settings").mockResolvedValue(SETTINGS);
    act(() => setStateForTests({ settings: null, settingsError: "boom" }));
    render(<RetentionCard />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Couldn't load the settings: boom");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(get).toHaveBeenCalled());
    expect(await screen.findAllByRole("switch", { name: "Never" })).toHaveLength(3);
  });

  it("Models: no health yet is a skeleton; a failed read is the error strip and Try again reads health", async () => {
    const h = vi.spyOn(api, "health").mockResolvedValue(null as unknown as Health);
    act(() => setStateForTests({ health: null, healthError: null }));
    const { unmount } = render(<ModelsCard />);
    expect(document.querySelector(".sysmodels .sysskel")).toHaveAttribute("aria-busy", "true");
    unmount();
    act(() => setStateForTests({ healthError: "down" }));
    render(<ModelsCard />);
    fireEvent.click(within(screen.getByRole("alert")).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(h).toHaveBeenCalled());
  });

  it("Dictation: a non-object /api/dictate answer does not crash; it is the error strip with Try again", async () => {
    act(() => setStateForTests({ host: host("linux"), hostStatus: "ok" }));
    const get = vi.spyOn(api, "dictate").mockResolvedValue("<!doctype html>" as never);
    render(<DictationCard />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveClass("serr");
    expect(alert).toHaveTextContent("Couldn't read the dictation state");
    const n = get.mock.calls.length;
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(n));
    // an object without `helper` is treated the same way
    get.mockResolvedValue({ installed: true } as never);
    fireEvent.click(within(await screen.findByRole("alert")).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't read the dictation state");
  });

  it("tiles: 'Couldn't load' for a failed load (This machine, Models, Dictionary, Documents, Storage)", async () => {
    vi.stubGlobal("fetch", vi.fn(async (u: RequestInfo | URL) => (String(u).startsWith("/api/vocabulary") ? json({ error: "boom" }, 500) : json([]))));
    act(() => setStateForTests({ host: null, hostStatus: "error", hostError: "boom", healthError: "down", providersError: "boom", settingsError: "boom" }));
    render(<SystemPage />);
    const bad = (name: RegExp) => expect(tile(name).querySelector(".schip.bad")).toHaveTextContent("Couldn't load");
    bad(/^This machine/);
    bad(/^Models/);
    fireEvent.click(screen.getByRole("tab", { name: /^Dictionary/ }));
    await waitFor(() => bad(/^Dictionary/));
    fireEvent.click(screen.getByRole("tab", { name: "Text & documents" }));
    bad(/^Documents/);
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    bad(/^Retention/);
    bad(/^Transcription defaults/);
    bad(/^Access password/);
  });

  it("tiles: a skeleton while loading (Models, Dictionary, Storage)", () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
    render(<SystemPage />);
    const sk = (name: RegExp) => expect(tile(name).querySelector(".sysd-sk")).not.toBeNull();
    sk(/^Models/);
    fireEvent.click(screen.getByRole("tab", { name: /^Dictionary/ }));
    sk(/^Dictionary/);
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    sk(/^Retention/);
    sk(/^Transcription defaults/);
    sk(/^Access password/);
  });
});

describe("#71-10 phone section picker", () => {
  const pickBtn = () => screen.getByRole("button", { name: /^System sections: / });

  it("one button: tab label + count chip, aria-haspopup=listbox, aria-expanded", () => {
    act(() => setStateForTests({ workers: [worker()] }));
    render(<SystemPage />);
    const b = pickBtn();
    expect(b).toHaveAttribute("aria-haspopup", "listbox");
    expect(b).toHaveAttribute("aria-expanded", "false");
    expect(b).toHaveAccessibleName("System sections: Machines & models, 1");
    expect(b.querySelector(".stcnt")).toHaveTextContent("1");
    // the tab strip stays in the DOM, so the panels' aria-labelledby still resolves
    expect(screen.getByRole("tablist", { name: "System sections" })).toBeInTheDocument();
    expect(document.getElementById(panel().getAttribute("aria-labelledby")!)).not.toBeNull();
  });

  it("opens a listbox of the 5 tabs with counts and ✓ on the open one; Esc closes and returns focus", () => {
    act(() => setStateForTests({ workers: [worker()] }));
    render(<SystemPage />);
    fireEvent.click(pickBtn());
    expect(pickBtn()).toHaveAttribute("aria-expanded", "true");
    const lb = screen.getByRole("listbox");
    expect(lb).toHaveFocus();
    const opts = within(lb).getAllByRole("option");
    expect(opts.map((o) => o.textContent)).toEqual(["✓Machines & models1", "Dictionary", "Text & documents", "Storage & access", "Connections"]);
    expect(opts[0]).toHaveAttribute("aria-selected", "true");
    expect(opts[0]).toHaveAccessibleName("Machines & models, 1");
    expect(opts.filter((o) => o.getAttribute("aria-selected") === "true")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Close" })).toBeInTheDocument();
    fireEvent.keyDown(lb, { key: "Escape" });
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(pickBtn()).toHaveFocus();
    expect(pickBtn()).toHaveAttribute("aria-expanded", "false");
  });

  it("↑/↓ + Enter picks a tab exactly like a tab click: first section, scroll top, URL and crumb", () => {
    render(<div className="main"><SystemPage /><Crumb /></div>);
    const main = document.querySelector<HTMLElement>(".main")!;
    fireEvent.click(tile(/^Workers/));
    main.scrollTop = 400;
    fireEvent.click(pickBtn());
    const lb = screen.getByRole("listbox");
    fireEvent.keyDown(lb, { key: "ArrowDown" });
    fireEvent.keyDown(lb, { key: "ArrowDown" });
    fireEvent.keyDown(lb, { key: "ArrowDown" });
    fireEvent.keyDown(lb, { key: "ArrowUp" });
    expect(lb).toHaveAttribute("aria-activedescendant", within(lb).getAllByRole("option")[2].id);
    fireEvent.keyDown(lb, { key: "Enter" });
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(pickBtn()).toHaveFocus();
    expect(screen.getByRole("tab", { name: "Text & documents" })).toHaveAttribute("aria-selected", "true");
    expect(openSections()).toEqual(["sysd-text-model"]);
    expect(main.scrollTop).toBe(0);
    expect(window.location.hash).toBe("#/system?tab=text");
    expect(screen.getByTestId("crumb")).toHaveTextContent("Text & documents · Text model");
    expect(pickBtn()).toHaveAccessibleName("System sections: Text & documents");
    fireEvent.click(pickBtn());
    expect(within(screen.getByRole("listbox")).getByRole("option", { name: /Text & documents/ })).toHaveAttribute("aria-selected", "true");
  });

  it("a click on an option picks it; Close shuts the list and returns focus", () => {
    const onChange = vi.fn();
    render(<SystemSectionPicker tabs={[{ id: "a", label: "A" }, { id: "b", label: "B", count: 3 }]} value="a" onChange={onChange} />);
    const b = screen.getByRole("button", { name: "System sections: A" });
    fireEvent.click(b);
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(b).toHaveFocus();
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.keyDown(b, { key: "ArrowDown" });
    fireEvent.click(screen.getByRole("option", { name: "B, 3" }));
    expect(onChange).toHaveBeenCalledWith("b");
  });

  it("CSS: the picker is hidden above 700 px and the tab strip hidden at ≤700 px (System only)", () => {
    expect(css).toMatch(/#p-system \.syspick \{ display: none;/);
    expect(css).toMatch(/@media \(max-width: 700px\) \{\n {2}#p-system \.stbar \.sttabs \{ display: none; \}\n {2}#p-system \.syspick \{ display: block; \}\n\}/);
    expect(css).toMatch(/#p-system \.syspick-b \{[^}]*height: 44px/);
    expect(css).toMatch(/#p-system \.syspick-o \{[^}]*min-height: 44px/);
    // the job page's tab strip is untouched
    expect(css).not.toMatch(/^\s*\.sttabs \{ display: none/m);
  });
});
