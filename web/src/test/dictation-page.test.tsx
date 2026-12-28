import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { CHANGE_DEBOUNCE_MS } from "../api/changes";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Dictation, DictateInfo, DictationList, Settings } from "../api/types";
import { COPIED_MS } from "../components/DictationEntry";
import { DictationHistoryRow } from "../components/DictationHistoryRow";
import { MobileTabs, Sidebar, TITLES } from "../components/Shell";
import * as clip from "../lib/clipboard";
import { hrefFor } from "../lib/router";
import { DICTATION_SEARCH_MS, DictationPage, shortcutLabel } from "../pages/Dictation";
import { HistoryPage } from "../pages/History";
import type { Job } from "../api/types";
import { emitChange } from "./changeFeed";
import { D1, D2, D3, D4, D5, D6, D7, D8, SAMPLES, dict } from "./dictationFixtures";

const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");

const list = (items: Dictation[], o: Partial<DictationList> = {}): DictationList => ({ items, next_cursor: null, keep_history: true, ...o });

const INFO = (o: Partial<DictateInfo> = {}): DictateInfo =>
  ({
    platform: "darwin", helper: { online: true }, installed: true, version: "0.1.0", running: true, autostart: true,
    shortcuts: { dictate: "RightAlt", translate: "Ctrl+Alt+T" }, kde_ok: false, app_url: null, translate_target: "en",
    cleanup: { mode: "on", style: "light", timeout_sec: 15 }, action: null, ...o,
  }) as DictateInfo;

const SETTINGS = { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "ar", dictation_history: true } as Settings;

function mount(opts: { lists?: (DictationList | Error)[]; info?: DictateInfo | Error; hash?: string; platform?: "darwin" | "linux" } = {}) {
  window.history.replaceState(null, "", opts.hash ?? "#/dictation");
  const lists = opts.lists ?? [list(SAMPLES)];
  let i = 0;
  const get = vi.spyOn(api, "dictations").mockImplementation(async () => {
    const r = lists[Math.min(i++, lists.length - 1)];
    if (r instanceof Error) throw r;
    return r;
  });
  const info = opts.info ?? INFO();
  vi.spyOn(api, "dictate").mockImplementation(async () => {
    if (info instanceof Error) throw info;
    return info;
  });
  act(() =>
    setStateForTests({
      host: { platform: opts.platform ?? "darwin" } as never,
      settings: SETTINGS,
      workers: null,
      health: null,
      live: "open",
    }),
  );
  const view = render(<DictationPage />);
  return { get, ...view };
}

const rows = () => screen.queryAllByRole("listitem").filter((li) => li.classList.contains("dk-it"));
const rowOf = (text: RegExp | string) => rows().find((r) => within(r).queryByText(text))!;
const flush = async (n = 6) => {
  for (let k = 0; k < n; k++) await act(async () => { await Promise.resolve(); });
};

beforeEach(() => {
  vi.spyOn(clip, "copyText").mockResolvedValue(true);
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("#72-1 B: the Dictation page in the nav", () => {
  it("sidebar item under History and the 5th phone tab; the title is Dictation / every take", () => {
    render(
      <>
        <Sidebar page="dictation" />
        <MobileTabs page="dictation" />
      </>,
    );
    for (const name of ["Pages", "Pages (compact)"]) {
      const nav = screen.getByRole("navigation", { name });
      const links = within(nav).getAllByRole("link");
      expect(links.map((a) => a.textContent)).toEqual(["Transcribe", "History", "Notes", "Dictation", "People", "System", "API"]); // 78-12T
      expect(within(nav).getByRole("link", { name: "Dictation" })).toHaveAttribute("aria-current", "page");
      expect(within(nav).getByRole("link", { name: "History" })).not.toHaveAttribute("aria-current");
    }
    // the Settings micro-label still sits right before System
    expect(document.querySelector(".nav .grp")!.nextElementSibling).toHaveAttribute("href", "#/system");
    expect(TITLES.dictation).toEqual(["Dictation", "/ every take"]);
  });
});

describe("#72-3 states (#71-11 patterns)", () => {
  it("loading: four fixed-height skeleton rows, aria-busy, nothing else", async () => {
    let release!: (v: DictationList) => void;
    vi.spyOn(api, "dictate").mockResolvedValue(INFO());
    vi.spyOn(api, "dictations").mockImplementation(() => new Promise((r) => (release = r)));
    act(() => setStateForTests({ host: { platform: "darwin" } as never, settings: SETTINGS }));
    const { container } = render(<DictationPage />);
    const sk = container.querySelectorAll(".dk-sk");
    expect(sk).toHaveLength(4);
    expect(sk[0].closest("[aria-busy=true]")).not.toBeNull();
    expect(screen.getByText("Loading dictations…")).toHaveClass("sr");
    expect(css).toMatch(/\.dk-sk \{[^}]*height: 70px/);
    await act(async () => release(list([D1])));
    expect(container.querySelectorAll(".dk-sk")).toHaveLength(0);
    expect(rows()).toHaveLength(1);
  });

  it("empty: the real key (Right ⌥, never RightAlt) and Open Dictation settings", async () => {
    mount({ lists: [list([])] });
    expect(await screen.findByRole("heading", { name: "No dictations yet" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("Right ⌥")).toBeInTheDocument());
    expect(document.body.textContent).not.toMatch(/RightAlt/);
    expect(screen.getByText(/Every take is kept here — even when clean-up or paste fails\./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Dictation settings" })).toHaveAttribute("href", "#/system?tab=machine&sec=dictation");
    expect(screen.getByRole("button", { name: "Clear dictation history…" })).toBeDisabled();
  });

  it("the key label follows the platform: a Mac chord in glyphs, a Linux single key by name", () => {
    expect(shortcutLabel(INFO({ shortcuts: { dictate: "Ctrl+Alt+D", translate: "x" } }), true)).toBe("⌃⌥D");
    expect(shortcutLabel(INFO({ platform: "linux", shortcuts: { dictate: "RightAlt", translate: "x" } }), false)).toBe("Right Alt");
    expect(shortcutLabel(INFO({ platform: "linux", shortcuts: { dictate: "Meta+Alt+D", translate: "x" } }), false)).toBe("Meta+Alt+D");
    expect(shortcutLabel(null, true)).toBeNull();
  });

  it("empty without the dictation state: a generic sentence, never a stored key name", async () => {
    mount({ lists: [list([])], info: new Error("helper offline") });
    expect(await screen.findByText(/Press your dictation shortcut and speak\./)).toBeInTheDocument();
  });

  it("history off and nothing kept: says so and links to the switch", async () => {
    mount({ lists: [list([], { keep_history: false })] });
    expect(await screen.findByRole("heading", { name: "Dictation history is off" })).toBeInTheDocument();
    expect(screen.getByText(/New takes aren't kept\. Turn on/)).toBeInTheDocument();
    expect(screen.getByText("Keep dictation history")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Dictation settings" })).toHaveAttribute("href", "#/system?tab=machine&sec=dictation");
  });

  it("history off with takes kept: the takes stay, with a note", async () => {
    mount({ lists: [list([D1], { keep_history: false })] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    expect(screen.getByRole("note")).toHaveTextContent("Dictation history is off — new takes aren't kept.");
    expect(within(screen.getByRole("note")).getByRole("link", { name: "Turn it on" })).toHaveAttribute("href", "#/system?tab=machine&sec=dictation");
  });

  it("couldn't load: the red strip with the reason and Try again, which reads again", async () => {
    const { get } = mount({ lists: [new Error("the app didn't answer"), list([D1])] });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't load dictations: the app didn't answer.");
    expect(alert).toHaveClass("serr");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(rows()).toHaveLength(1));
    expect(get).toHaveBeenCalledTimes(2);
  });

  it("a filter with no match: No dictations match + Clear filters", async () => {
    mount({ lists: [list([])], hash: "#/dictation?status=failed" });
    expect(await screen.findByRole("heading", { name: "No dictations match" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(location.hash).toBe("#/dictation"));
  });
});

describe("#72-3 entry anatomy", () => {
  it("text first, then app · client · mode · duration, the step strip, one status word + reason", async () => {
    mount();
    await waitFor(() => expect(rows()).toHaveLength(8));
    const r1 = rows()[0];
    expect(within(r1).getByRole("button", { name: D1.text.cleaned! })).toHaveAttribute("aria-expanded", "false");
    expect(r1.querySelector(".dk-meta")!.textContent).toBe("MailMacDictate6.2 s");
    expect([...r1.querySelectorAll(".dk-meta span")].map((s) => s.textContent)).toEqual(["Mail", "Mac", "Dictate", "6.2 s"]);
    expect(within(r1).getByRole("list", { name: "Steps" })).toHaveTextContent("TranscribedTurboCleaned uplightPastedinto Mail");
    expect(r1.querySelector(".dk-stat .schip")).toHaveTextContent("Pasted");
    expect(r1.querySelector(".dk-stat .schip")).toHaveClass("ok");

    const r2 = rowOf(D2.text.spoken!);
    expect(r2.querySelector(".dk-stat")).toHaveTextContent("Pasted as spoken");
    expect(r2.querySelector(".dk-stat small")).toHaveTextContent("clean-up timed out (15 s)");
    expect(r2.querySelector(".dk-stat .schip")).toHaveClass("warn");

    const r4 = rows()[3];
    expect(r4.querySelector(".dk-txt")).toHaveTextContent("No text — the worker was offline. The 9.1 s of audio is kept.");
    expect(r4.querySelector(".dk-txt")).toHaveClass("none");
    expect(within(r4).getByRole("button", { name: /Re-transcribe/ })).toBeEnabled();
    expect(r4.querySelector(".dk-stat")).toHaveTextContent("Failedworker offline · audio kept");

    const r6 = rowOf(D6.text.translated!);
    expect(r6.querySelector(".dk-txt")).toHaveAttribute("dir", "rtl");
    expect(r6.querySelector(".dk-meta")).toHaveTextContent("Translate → Arabic");

    const r8 = rowOf(D8.text.cleaned!);
    expect(r8.querySelector(".dk-meta .gone")).toHaveTextContent("audio deleted");
    // one visible button per row (+ ⋯)
    for (const r of rows()) expect(r.querySelectorAll(".dk-acts > .btn")).toHaveLength(1);
  });

  it("Copy → Copied for 2 s, announced, then back to Copy", async () => {
    mount({ lists: [list([D1])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    vi.useFakeTimers();
    const btn = screen.getByRole("button", { name: /^Copy: Hi Sara/ });
    await act(async () => {
      fireEvent.click(btn);
    });
    expect(clip.copyText).toHaveBeenCalledWith(D1.text.cleaned);
    expect(btn).toHaveTextContent("Copied");
    expect(btn).toHaveClass("dk-ok");
    expect(rows()[0].querySelector("[role=status]")).toHaveTextContent("Copied");
    act(() => vi.advanceTimersByTime(COPIED_MS - 10));
    expect(btn).toHaveTextContent("Copied");
    act(() => vi.advanceTimersByTime(20));
    expect(btn).toHaveTextContent("Copy");
    expect(rows()[0].querySelector("[role=status]")).toHaveTextContent("");
  });

  it("a copy the browser refuses says so in the row", async () => {
    vi.spyOn(clip, "copyText").mockResolvedValue(false);
    mount({ lists: [list([D1])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /^Copy:/ }));
    });
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't copy");
  });
});

describe("#72-1 the row opens in place", () => {
  it("Spoken / Cleaned up (pasted tag) / Steps / Take, each text with its own Copy", async () => {
    mount({ lists: [list([D1, D2])] });
    await waitFor(() => expect(rows()).toHaveLength(2));
    const txt = within(rows()[0]).getByRole("button", { name: D1.text.cleaned! });
    fireEvent.click(txt);
    expect(txt).toHaveAttribute("aria-expanded", "true");
    const region = screen.getByRole("region", { name: "Dictation details" });
    expect(txt).toHaveAttribute("aria-controls", region.id);
    expect([...region.querySelectorAll("dt")].map((d) => d.textContent)).toEqual(["Spoken", "Cleaned up", "Steps", "Take"]);
    expect(within(region).getByText("pasted")).toHaveClass("dk-tag");
    expect(within(region).getByText("pasted").closest("dd")).toHaveTextContent(D1.text.cleaned!);
    expect(within(region).getByRole("list", { name: "Steps" })).toHaveTextContent("Turbo · 1.1 s");
    expect(region).toHaveTextContent("Mail · Whisper Dictate 0.1.0 on Mac · 6.2 s audio");
    await act(async () => {
      fireEvent.click(within(region).getByRole("button", { name: "Copy Spoken" }));
    });
    expect(clip.copyText).toHaveBeenCalledWith(D1.text.spoken);
    expect(within(region).getByRole("button", { name: "Spoken: copied" })).toHaveTextContent("Copied");
    // only one row is open at a time
    fireEvent.click(within(rows()[1]).getByRole("button", { name: D2.text.spoken! }));
    expect(screen.getAllByRole("region", { name: "Dictation details" })).toHaveLength(1);
    expect(rows()[1]).toHaveClass("open");
    expect(screen.getByRole("region", { name: "Dictation details" })).toHaveTextContent("not cleaned — timed out after 15 s");
  });

  it("Re-transcribe…: inline row, Turbo by default where the worker has no Cohere, Clean up again ticked", async () => {
    mount({ lists: [list([D3])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    fireEvent.click(within(rows()[0]).getByRole("button", { name: D3.text.translated! }));
    const open = screen.getByRole("button", { name: "Re-transcribe…" });
    fireEvent.click(open);
    expect(open).toHaveAttribute("aria-expanded", "true");
    const group = screen.getByRole("group", { name: "Re-transcribe" });
    const sel = within(group).getByRole("combobox", { name: "Model" }) as HTMLSelectElement;
    expect(sel.value).toBe("turbo");
    expect(document.activeElement).toBe(sel);
    const opts = [...sel.options].map((o) => [o.textContent, o.disabled]);
    expect(opts).toEqual([["Turbo · fast", false]]);
    expect(within(group).getByRole("checkbox", { name: /Clean up again \(light\)/ })).toBeChecked();
    expect(group).toHaveTextContent("Runs on this Mac from the kept audio. Nothing is pasted — the new text replaces this one, ready to copy.");
    // Esc closes it and returns focus
    fireEvent.keyDown(sel, { key: "Escape" });
    expect(screen.queryByRole("group", { name: "Re-transcribe" })).toBeNull();
    expect(document.activeElement).toBe(open);
  });

  it("Re-transcribe on the default model sends no model (the server picks, D2/D3) plus the clean-up, then the row says Re-transcribing (old text kept)", async () => {
    const running: Dictation = { ...D1, status: "running", steps: { ...D1.steps, retranscribe: { status: "running", at: D1.created_at, model: "turbo", job_id: "j2" } } };
    const post = vi.spyOn(api, "retranscribeDictation").mockResolvedValue(running);
    mount({ lists: [list([D1])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    fireEvent.click(within(rows()[0]).getByRole("button", { name: D1.text.cleaned! }));
    fireEvent.click(screen.getByRole("button", { name: "Re-transcribe…" }));
    await act(async () => {
      fireEvent.click(within(screen.getByRole("group", { name: "Re-transcribe" })).getByRole("button", { name: "Re-transcribe" }));
    });
    expect(post).toHaveBeenCalledWith(D1.id, { cleanup: true, style: "light" });
    const r = rows()[0];
    expect(r.querySelector(".dk-stat")).toHaveTextContent("Re-transcribing");
    expect(r.querySelector(".dk-stat small")).toHaveTextContent("on Turbo · This Mac");
    expect(r.querySelector(".dk-stat .schip")).toHaveClass("busy");
    expect(r).toHaveAttribute("aria-busy", "true");
    expect(within(r).getByRole("button", { name: D1.text.cleaned! })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Re-transcribe" })).toBeNull();
    // nothing more can start on it while it runs
    expect(screen.getByRole("button", { name: "Re-transcribe…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Delete" })).toBeDisabled();
  });

  it("a picked non-default model is sent; with Cohere listed it is the default and is left out", async () => {
    const post = vi.spyOn(api, "retranscribeDictation").mockResolvedValue(D1);
    mount({ lists: [list([D1])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    const row = (id: string) => ({ id, name: id, present: true, loaded: false, size_bytes: 1, default: false, downloadable: true });
    act(() => setStateForTests({ health: { worker: { model_present: true, models: [{ key: "turbo", installed: true }] } } as never, workers: [{ id: "w", enabled: true, is_default: true, kind: "openai_compatible", models_capable: true, models: [row("large-v3-turbo"), row("cohere-transcribe-2")] }] as never }));
    fireEvent.click(within(rows()[0]).getByRole("button", { name: D1.text.cleaned! }));
    for (const [pick, sent] of [["turbo", { model: "turbo" }], ["cohere", {}]] as const) {
      fireEvent.click(screen.getByRole("button", { name: "Re-transcribe…" }));
      const group = screen.getByRole("group", { name: "Re-transcribe" });
      const sel = within(group).getByRole("combobox", { name: "Model" }) as HTMLSelectElement;
      expect([...sel.options].map((o) => o.value)).toEqual(["cohere", "turbo"]);
      fireEvent.change(sel, { target: { value: pick } });
      await act(async () => {
        fireEvent.click(within(group).getByRole("button", { name: "Re-transcribe" }));
      });
      expect(post).toHaveBeenLastCalledWith(D1.id, { ...sent, cleanup: true, style: "light" });
    }
  });

  it("unticking Clean up again sends cleanup: false", async () => {
    const post = vi.spyOn(api, "retranscribeDictation").mockResolvedValue(D1);
    mount({ lists: [list([D1])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    fireEvent.click(within(rows()[0]).getByRole("button", { name: D1.text.cleaned! }));
    fireEvent.click(screen.getByRole("button", { name: "Re-transcribe…" }));
    const group = screen.getByRole("group", { name: "Re-transcribe" });
    fireEvent.change(within(group).getByRole("combobox", { name: "Model" }), { target: { value: "turbo" } });
    fireEvent.click(within(group).getByRole("checkbox"));
    await act(async () => {
      fireEvent.click(within(group).getByRole("button", { name: "Re-transcribe" }));
    });
    expect(post).toHaveBeenCalledWith(D1.id, { cleanup: false });
  });

  it("clean-up off (and never run on this take): no Clean up again tick", async () => {
    mount({ lists: [list([D2])], info: INFO({ cleanup: { mode: "off", style: "light", timeout_sec: 15 } }) });
    await waitFor(() => expect(rows()).toHaveLength(1));
    fireEvent.click(within(rows()[0]).getByRole("button", { name: D2.text.spoken! }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Re-transcribe…" }));
    expect(within(screen.getByRole("group", { name: "Re-transcribe" })).queryByRole("checkbox")).toBeNull();
  });

  it("a refusal stays in the row, the old text kept (409 audio_gone, model_not_installed)", async () => {
    vi.spyOn(api, "retranscribeDictation").mockRejectedValue(new ApiError(409, "x", "x", { code: "model_not_installed" }));
    mount({ lists: [list([D1])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    fireEvent.click(within(rows()[0]).getByRole("button", { name: D1.text.cleaned! }));
    fireEvent.click(screen.getByRole("button", { name: "Re-transcribe…" }));
    await act(async () => {
      fireEvent.click(within(screen.getByRole("group", { name: "Re-transcribe" })).getByRole("button", { name: "Re-transcribe" }));
    });
    expect(screen.getByRole("alert")).toHaveTextContent("That model isn't downloaded on this worker yet.");
    expect(screen.getByRole("group", { name: "Re-transcribe" })).toBeInTheDocument();
  });

  it("audio gone: Re-transcribe is disabled and says why, with the Retention link", async () => {
    mount({ lists: [list([D8])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    fireEvent.click(within(rows()[0]).getByRole("button", { name: D8.text.cleaned! }));
    expect(screen.getByRole("button", { name: "Re-transcribe…" })).toBeDisabled();
    const why = document.querySelector(".dk-why")!;
    expect(why).toHaveTextContent("Re-transcribe needs the audio — audio deleted after 7 days (Storage & access → Retention)");
    expect(within(why as HTMLElement).getByRole("link")).toHaveAttribute("href", hrefFor.systemSection("retention"));
    expect(screen.getByRole("region", { name: "Dictation details" })).toHaveTextContent("audio deleted after 7 days");
  });

  it("a failed take: the row's button is Re-transcribe and opens the inline row", async () => {
    mount({ lists: [list([D4])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    fireEvent.click(within(rows()[0]).getByRole("button", { name: "Re-transcribe" }));
    expect(screen.getByRole("group", { name: "Re-transcribe" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Re-run clean-up" })).toBeDisabled();
  });

  it("Re-run clean-up: Cleaning… then the new answer; a refusal shows as the step line", async () => {
    let done!: (d: Dictation) => void;
    const refused: Dictation = { ...D2, text: { ...D2.text, cleaned: null, copy: D2.text.spoken }, steps: { ...D2.steps, cleanup: { status: "refused", at: D2.created_at, reason: "guard:echo", style: "light" } } };
    const post = vi.spyOn(api, "cleanupDictation").mockImplementation(() => new Promise((r) => (done = r)));
    mount({ lists: [list([D2])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    fireEvent.click(within(rows()[0]).getByRole("button", { name: D2.text.spoken! }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Re-run clean-up" }));
    expect(post).toHaveBeenCalledWith(D2.id, { style: "light" });
    expect(screen.getByRole("button", { name: "Cleaning…" })).toBeDisabled();
    await act(async () => done(refused));
    expect(screen.getByRole("button", { name: "Re-run clean-up" })).toBeEnabled();
    expect(rows()[0].querySelector(".dk-steps")).toHaveTextContent("Clean-up refusedit repeated the instructions");
  });

  it("a re-clean error is said in the row (no toast)", async () => {
    vi.spyOn(api, "cleanupDictation").mockRejectedValue(new ApiError(409, "x", "x", { code: "no_text_model" }));
    mount({ lists: [list([D2])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    fireEvent.click(within(rows()[0]).getByRole("button", { name: D2.text.spoken! }));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Re-run clean-up" }));
    });
    expect(screen.getByRole("alert")).toHaveTextContent("No local text model is set up for clean-up");
  });
});

describe("#72 ⋯ menu and Delete", () => {
  it("⋯: Re-transcribe… · Re-run clean-up · Open recording · Delete; Esc closes back on ⋯", async () => {
    mount({ lists: [list([D1])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    const more = within(rows()[0]).getByRole("button", { name: "More for this dictation" });
    expect(more).toHaveAttribute("aria-haspopup", "menu");
    fireEvent.click(more);
    const menu = await screen.findByRole("menu", { name: "More for this dictation" });
    expect(within(menu).getAllByRole("menuitem").map((m) => m.textContent)).toEqual(["Re-transcribe…", "Re-run clean-up", "Open recording", "Delete"]);
    expect(within(menu).getByRole("menuitem", { name: "Open recording" })).toHaveAttribute("href", `#/job/${D1.job_id}`);
    fireEvent.keyDown(menu, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(more);
  });

  it("⋯ → Re-run clean-up is disabled on a take with no text", async () => {
    mount({ lists: [list([D4])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    fireEvent.click(within(rows()[0]).getByRole("button", { name: "More for this dictation" }));
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByRole("menuitem", { name: "Re-run clean-up" })).toBeDisabled();
  });

  it("Delete: inline confirm (Cancel focused, Esc cancels), then the row goes", async () => {
    const del = vi.spyOn(api, "deleteDictation").mockResolvedValue(undefined);
    mount({ lists: [list([D1, D2])] });
    await waitFor(() => expect(rows()).toHaveLength(2));
    fireEvent.click(within(rows()[0]).getByRole("button", { name: "More for this dictation" }));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("menuitem", { name: "Delete" }));
    let dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent("Delete this dictation? Its text and audio are deleted.");
    expect(document.activeElement).toBe(within(dlg).getByRole("button", { name: "Cancel" }));
    fireEvent.keyDown(dlg, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement).toHaveTextContent("Delete");
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    dlg = screen.getByRole("alertdialog");
    await act(async () => {
      fireEvent.click(within(dlg).getByRole("button", { name: "Delete" }));
    });
    expect(del).toHaveBeenCalledWith(D1.id);
    expect(rows()).toHaveLength(1);
    expect(screen.queryByRole("region", { name: "Dictation details" })).toBeNull();
  });

  it("Delete while it runs elsewhere: 409 running is said in the row", async () => {
    vi.spyOn(api, "deleteDictation").mockRejectedValue(new ApiError(409, "x", "x", { code: "running" }));
    mount({ lists: [list([D1])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    fireEvent.click(within(rows()[0]).getByRole("button", { name: D1.text.cleaned! }));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await act(async () => {
      fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete" }));
    });
    expect(screen.getByRole("alert")).toHaveTextContent("still running");
    expect(rows()).toHaveLength(1);
  });
});

describe("#72 Clear dictation history…", () => {
  it("red confirm under the header with the count; Cancel focused; Esc cancels", async () => {
    mount();
    await waitFor(() => expect(rows()).toHaveLength(8));
    const btn = screen.getByRole("button", { name: "Clear dictation history…" });
    expect(btn).toHaveClass("ghost", "danger");
    fireEvent.click(btn);
    expect(btn).toHaveAttribute("aria-expanded", "true");
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent("Delete all 8 dictations? Their text and audio are deleted for good. Recordings, Live and other transcripts stay.");
    expect(within(dlg).getByRole("button", { name: "Delete all" })).toHaveClass("dangerfill");
    expect(document.activeElement).toBe(within(dlg).getByRole("button", { name: "Cancel" }));
    fireEvent.keyDown(dlg, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement).toBe(btn);
  });

  it("the count comes from the backend's total when paged or filtered", async () => {
    mount({ lists: [list([D1, D2], { next_cursor: "2", total: 61 })], hash: "#/dictation?client=mac" });
    await waitFor(() => expect(rows()).toHaveLength(2));
    fireEvent.click(screen.getByRole("button", { name: "Clear dictation history…" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("Delete all 61 dictations?");
  });

  it("Delete all clears and reads again; without a total the count is not guessed while more pages exist", async () => {
    const clear = vi.spyOn(api, "clearDictations").mockResolvedValue({ deleted: 60 });
    mount({ lists: [list(SAMPLES, { next_cursor: "50" }), list([])] });
    await waitFor(() => expect(rows()).toHaveLength(8));
    fireEvent.click(screen.getByRole("button", { name: "Clear dictation history…" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("Delete every dictation?");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Delete all" }));
    });
    expect(clear).toHaveBeenCalledTimes(1);
    expect(await screen.findByRole("status", { name: "" })).toBeDefined();
    expect(screen.getByText("Deleted 60 dictations.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("heading", { name: "No dictations yet" })).toBeInTheDocument());
  });

  it("409 while a re-transcription runs: wait, then try again", async () => {
    vi.spyOn(api, "clearDictations").mockRejectedValue(new ApiError(409, "x", "x", { code: "running" }));
    mount({ lists: [list([D1])] });
    await waitFor(() => expect(rows()).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: "Clear dictation history…" }));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Delete all" }));
    });
    expect(screen.getByRole("alert")).toHaveTextContent("Wait for the running re-transcription, then try again.");
    expect(rows()).toHaveLength(1);
  });
});

describe("#72-1 search and filters", () => {
  it("search (debounced), Mac/Linux, time, status and mode go to the API and the URL", async () => {
    const { get } = mount({ lists: [list(SAMPLES)] });
    await waitFor(() => expect(rows()).toHaveLength(8));
    expect(get).toHaveBeenLastCalledWith(expect.objectContaining({ limit: 50 }));
    fireEvent.click(screen.getByRole("button", { name: "Linux" }));
    expect(screen.getByRole("button", { name: "Linux" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.objectContaining({ client: "linux" })));
    fireEvent.change(screen.getByRole("combobox", { name: "Status" }), { target: { value: "partial" } });
    await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.objectContaining({ client: "linux", status: "partial" })));
    fireEvent.change(screen.getByRole("combobox", { name: "Mode" }), { target: { value: "translate" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Time" }), { target: { value: "7d" } });
    await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.objectContaining({ mode: "translate", since: expect.any(String) })));
    expect(location.hash).toBe("#/dictation?client=linux&status=partial&mode=translate&range=7d");
    const calls = get.mock.calls.length;
    fireEvent.change(screen.getByRole("searchbox", { name: "Search dictations" }), { target: { value: "budget" } });
    expect(get.mock.calls.length).toBe(calls); // not on every keystroke
    await new Promise((r) => setTimeout(r, DICTATION_SEARCH_MS + 50));
    await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.objectContaining({ q: "budget" })));
    expect(location.hash).toContain("q=budget");
    // Clear resets every filter
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    await waitFor(() => expect(location.hash).toBe("#/dictation"));
  });

  it("a deep link opens with its filters", async () => {
    const { get } = mount({ hash: "#/dictation?q=bank&client=mac&mode=translate" });
    await waitFor(() => expect(get).toHaveBeenCalled());
    expect(get).toHaveBeenCalledWith(expect.objectContaining({ q: "bank", client: "mac", mode: "translate" }));
    expect(screen.getByRole("searchbox", { name: "Search dictations" })).toHaveValue("bank");
    expect(screen.getByRole("button", { name: "Mac" })).toHaveAttribute("aria-pressed", "true");
  });

  it("Show more pages with the cursor and appends", async () => {
    const { get } = mount({ lists: [list([D1, D2], { next_cursor: "2" }), list([D3], { next_cursor: null })] });
    await waitFor(() => expect(rows()).toHaveLength(2));
    expect(screen.getByText(/Showing 2 dictations · more below/)).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    });
    expect(get).toHaveBeenLastCalledWith(expect.objectContaining({ cursor: "2" }));
    expect(rows()).toHaveLength(3);
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
    expect(screen.getByText("Showing 3 dictations")).toBeInTheDocument();
  });
});

describe("#72 live updates (topic `dictations`, #69)", () => {
  const wait = () => act(async () => { await new Promise((r) => setTimeout(r, CHANGE_DEBOUNCE_MS + 50)); });

  it("review W1: a live event during Show more does not drop the page or leave it busy", async () => {
    let releaseMore!: (v: DictationList) => void;
    const first = list([D1, D2], { next_cursor: "2" });
    const get = vi.spyOn(api, "dictations").mockImplementation(async (q) => {
      if (q?.cursor) return new Promise<DictationList>((r) => (releaseMore = r));
      return first;
    });
    vi.spyOn(api, "dictate").mockResolvedValue(INFO());
    act(() => setStateForTests({ host: { platform: "darwin" } as never, settings: SETTINGS, live: "open" }));
    window.history.replaceState(null, "", "#/dictation");
    render(<DictationPage />);
    await waitFor(() => expect(rows()).toHaveLength(2));
    fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(screen.getByRole("button", { name: "Loading…" })).toBeDisabled();
    emitChange("dictations");
    await wait();
    await waitFor(() => expect(get).toHaveBeenCalledTimes(3));
    await act(async () => releaseMore(list([D3], { next_cursor: null })));
    expect(rows()).toHaveLength(3);
    expect(screen.queryByRole("button", { name: /Loading…|Show more/ })).toBeNull();
    expect(screen.getByText("Showing 3 dictations")).toBeInTheDocument();
  });

  it("review S2: a live event keeps the rows paged in and Show more's cursor", async () => {
    const fresh = dict({ id: "new", mins: 0, text: { spoken: "A brand new take" } });
    const get = vi.spyOn(api, "dictations").mockImplementation(async (q) => {
      if (q?.cursor === "2") return list([D3, D4], { next_cursor: "4" });
      if (get.mock.calls.length > 2) return list([fresh, D1], { next_cursor: "2" });
      return list([D1, D2], { next_cursor: "2" });
    });
    vi.spyOn(api, "dictate").mockResolvedValue(INFO());
    act(() => setStateForTests({ host: { platform: "darwin" } as never, settings: SETTINGS, live: "open" }));
    window.history.replaceState(null, "", "#/dictation");
    render(<DictationPage />);
    await waitFor(() => expect(rows()).toHaveLength(2));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    });
    expect(rows()).toHaveLength(4);
    emitChange("dictations");
    await wait();
    // the new take on top; D2 slid below the first page and stays, with D3 and D4 paged in
    await waitFor(() => expect(rows()).toHaveLength(5));
    expect(rows().map((r) => r.querySelector(".dk-txt")!.textContent)).toEqual(["A brand new take", D1.text.cleaned, D2.text.spoken, D3.text.translated, expect.stringMatching(/^No text/)]);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    });
    expect(get).toHaveBeenLastCalledWith(expect.objectContaining({ cursor: "4" }));
  });

  it("a new take appears at the top without a reload, the open row stays open", async () => {
    const fresh = dict({ id: "new", mins: 0, app: { id: null, name: "Notes" }, text: { spoken: "A brand new take" } });
    const { get } = mount({ lists: [list([D1, D2]), list([fresh, D1, D2])] });
    await waitFor(() => expect(rows()).toHaveLength(2));
    fireEvent.click(within(rows()[1]).getByRole("button", { name: D2.text.spoken! }));
    emitChange("dictations");
    await act(async () => {
      await new Promise((r) => setTimeout(r, CHANGE_DEBOUNCE_MS + 50));
    });
    await waitFor(() => expect(rows()).toHaveLength(3));
    expect(rows()[0]).toHaveTextContent("A brand new take");
    expect(rows()[2]).toHaveClass("open");
    // no highlight (owner, #69) and no skeleton flash
    expect(document.querySelectorAll(".dk-sk")).toHaveLength(0);
    expect(get).toHaveBeenCalledTimes(2);
  });
});

describe("#72-2 Keep dictation history switch (Dictation card row)", () => {
  const mountRow = (s: Partial<Settings> | null = SETTINGS) => {
    act(() => setStateForTests({ settings: s as Settings | null }));
    return render(<dl className="kv"><DictationHistoryRow /></dl>);
  };

  it("on by default: the #71-7 switch, named by the row and its words, with the retention line", () => {
    mountRow({ ...SETTINGS, dictation_history: undefined });
    const sw = screen.getByRole("switch", { name: "Dictation history Keep dictation history" });
    expect(sw).toHaveAttribute("aria-checked", "true");
    expect(sw).toHaveClass("lswitch", "on");
    expect(sw).toHaveAccessibleDescription(/every take, even when clean-up or paste fails · audio 7 days \(Retention\)/);
    expect(screen.getByRole("link", { name: "Retention" })).toHaveAttribute("href", hrefFor.systemSection("retention"));
    expect(screen.getByRole("link", { name: "Open history" })).toHaveAttribute("href", "#/dictation");
  });

  it("turning it off saves dictation_history: false and says the kept takes stay", async () => {
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ ...SETTINGS, dictation_history: false });
    mountRow();
    await act(async () => {
      fireEvent.click(screen.getByRole("switch"));
    });
    expect(save).toHaveBeenCalledWith({ dictation_history: false });
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
    expect(screen.getByText("new takes aren't kept · the ones already kept stay until you clear them")).toBeInTheDocument();
  });

  it("a failed save goes back and says why", async () => {
    vi.spyOn(api, "saveSettings").mockRejectedValue(new Error("422 dictation_history must be a boolean"));
    mountRow();
    await act(async () => {
      fireEvent.click(screen.getByRole("switch"));
    });
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't save: 422");
  });

  it("disabled until the settings are read", () => {
    mountRow(null);
    expect(screen.getByRole("switch")).toBeDisabled();
  });

  it("audio retention 0 / never reads as such", () => {
    mountRow({ ...SETTINGS, audio_retention_days: 0 });
    expect(screen.getByRole("switch")).toHaveAccessibleDescription(/audio removed after transcription/);
  });
});

describe("#72 phone (390 px) CSS", () => {
  it("rows stack, targets are 44 px, the strip hides, the status moves to the time line", () => {
    const phone = css.slice(css.indexOf("#72 DICTATION HISTORY"));
    expect(phone).toMatch(/\.dk-it \{ grid-template-columns: minmax\(0, 1fr\)/);
    expect(phone).toMatch(/\.dk-acts \.btn, \.dk-acts \.iconbtn[^{]*\{ min-height: 44px; height: 44px; \}/);
    expect(phone).toMatch(/\.dk-steps:not\(\.long\) \{ display: none; \}/);
    expect(phone).toMatch(/\.dk-when \.schip \{ display: inline-flex; \}/);
    expect(phone).toMatch(/\.dk-txt \{ -webkit-line-clamp: 3/);
    // no fixed width wider than a phone in the row anatomy
    expect(phone).toMatch(/\.dk-txt \{[^}]*overflow-wrap: anywhere/);
  });
});

// keep the fixtures honest: the spec's eight takes
it("the fixtures are the spec's eight sample takes", () => {
  expect([D1, D2, D3, D4, D5, D6, D7, D8].map((d) => d.id)).toEqual(SAMPLES.map((d) => d.id));
});

describe("#72-1 B: History hides dictation rows by default", () => {
  const job = (id: string, filename: string, source: Job["source"]): Job =>
    ({
      id, filename, source, size_bytes: 1, audio_sec: 5, language_req: "auto", language: "en", language_source: "detected", prompt: "",
      status: "done", progress: 1, eta_sec: null, queue_position: null, error: null, created_at: new Date(2026, 10, 9, 13).toISOString(),
      started_at: null, finished_at: null, processing_sec: 1, speed_x: 5, segment_count: 1, audio_available: true,
      documents: { status: "none", error: null, files: [] }, model: "turbo",
    }) as unknown as Job;

  it("a dictation job is not listed under Any source; Source: Dictation shows only it", async () => {
    window.history.replaceState(null, "", "#/history");
    vi.spyOn(api, "jobs").mockResolvedValue({ items: [job("u1", "Weekly sync.m4a", "upload"), job("d1", "Dictation · Mac · 13:21:04", "dictation")], next_cursor: null });
    act(() => setStateForTests({ jobs: [], settings: SETTINGS }));
    const jobs = vi.mocked(api.jobs);
    render(<HistoryPage />);
    await screen.findByText("Weekly sync.m4a");
    // review W2: the server hides them (SQL, before paging); the page-side check is only a backstop
    expect(jobs).toHaveBeenLastCalledWith(expect.objectContaining({ exclude_source: "dictation" }));
    expect(screen.queryByText("Dictation · Mac · 13:21:04")).toBeNull();
    const src = screen.getByRole("combobox", { name: "Source" }) as HTMLSelectElement;
    expect([...src.options].map((o) => o.textContent)).toContain("Dictation");
    fireEvent.change(src, { target: { value: "dictation" } });
    expect(await screen.findByText("Dictation · Mac · 13:21:04")).toBeInTheDocument();
    expect(screen.queryByText("Weekly sync.m4a")).toBeNull();
    await waitFor(() => expect(jobs).toHaveBeenLastCalledWith(expect.objectContaining({ source: "dictation" })));
    expect(jobs.mock.lastCall?.[0]).not.toHaveProperty("exclude_source");
    await waitFor(() => expect(location.hash).toBe("#/history?source=dictation"));
  });

  it("only dictation jobs: History is empty, not a 'filters hide them' message", async () => {
    window.history.replaceState(null, "", "#/history");
    vi.spyOn(api, "jobs").mockResolvedValue({ items: [job("d1", "Dictation · Mac · 13:21:04", "dictation")], next_cursor: null });
    act(() => setStateForTests({ jobs: [], settings: SETTINGS }));
    render(<HistoryPage />);
    expect(await screen.findByRole("heading", { name: "No recordings yet" })).toBeInTheDocument();
  });
});
