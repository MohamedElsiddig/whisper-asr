/**
 * #74-1 A (owner-approved 10 Nov): edit entries on the Dictation page, the Mode filter's Edit, the §3.4 states, and
 * the #74 item 9 fix (the filter row's Clear is styled on this page too). No network: `api.*` is mocked.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Dictation, DictateInfo, DictationList, Settings } from "../api/types";
import * as clip from "../lib/clipboard";
import { hrefFor } from "../lib/router";
import { DictationPage } from "../pages/Dictation";
import { D1, D3, E_ARABIC, E_GUARD, E_NO_MODEL, E_NOT_EDIT, E_REPLACED, E_TERMINAL, EDITS, editDict } from "./dictationFixtures";

const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
const list = (items: Dictation[], o: Partial<DictationList> = {}): DictationList => ({ items, next_cursor: null, keep_history: true, ...o });
const INFO = (o: Partial<DictateInfo> = {}): DictateInfo =>
  ({
    platform: "darwin", helper: { online: true }, installed: true, version: "0.1.0", running: true, autostart: true,
    shortcuts: { dictate: "RightAlt", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E" }, kde_ok: false, app_url: null, translate_target: "en",
    cleanup: { mode: "on", style: "light", timeout_sec: 15 }, action: null, ...o,
  }) as DictateInfo;
const SETTINGS = { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "ar", dictation_history: true } as Settings;

function mount(opts: { lists?: DictationList[]; info?: DictateInfo; hash?: string; platform?: "darwin" | "linux" } = {}) {
  window.history.replaceState(null, "", opts.hash ?? "#/dictation");
  const lists = opts.lists ?? [list([E_REPLACED, D1, ...EDITS.slice(1), D3])];
  let i = 0;
  const get = vi.spyOn(api, "dictations").mockImplementation(async () => lists[Math.min(i++, lists.length - 1)]);
  vi.spyOn(api, "dictate").mockResolvedValue(opts.info ?? INFO());
  act(() => setStateForTests({ host: { platform: opts.platform ?? "darwin" } as never, settings: SETTINGS, workers: null, health: null, live: "open" }));
  const view = render(<DictationPage />);
  return { get, ...view };
}
const rows = () => screen.queryAllByRole("listitem").filter((li) => li.classList.contains("dk-it"));
const rowOf = (text: RegExp | string) =>
  rows().find((r) => {
    const t = r.querySelector(".dk-txt")!.textContent ?? "";
    return typeof text === "string" ? t === text : text.test(t);
  })!;
const flush = async (n = 6) => {
  for (let k = 0; k < n; k++) await act(async () => { await Promise.resolve(); });
};
const open = (row: HTMLElement) => fireEvent.click(row.querySelector(".dk-txt")!);
const details = (row: HTMLElement) => within(row).getByRole("region", { name: "Dictation details" });
const dd = (row: HTMLElement, label: string) => {
  const dt = [...row.querySelectorAll(".dk-det .kv dt")].find((d) => d.textContent === label);
  return dt?.nextElementSibling as HTMLElement;
};

beforeEach(() => {
  vi.spyOn(clip, "copyText").mockResolvedValue(true);
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("#74-1 A: an edit row is text-first", () => {
  it("headline = the result; the meta line starts with ✎ “instruction”, then app · client · Edit · <op> · seconds", async () => {
    mount();
    await flush();
    const r = rowOf("Could you please send me the file by tomorrow? Thank you.");
    expect(r.querySelector(".dk-txt")).toHaveTextContent("Could you please send me the file by tomorrow? Thank you.");
    const meta = r.querySelector(".dk-meta")!;
    const first = meta.firstElementChild!;
    expect(first).toHaveClass("ins");
    expect(first).toHaveTextContent("“make it formal”");
    // the pencil is decoration; the instruction is real text
    expect(first.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    expect([...meta.children].map((c) => c.textContent)).toEqual(["“make it formal”", "Mail", "Mac", "Edit · Formal", "1.6 s"]);
    expect(within(r.querySelector(".dk-stat") as HTMLElement).getByText("Replaced")).toHaveClass("schip", "ok");
    expect([...r.querySelectorAll(".dk-steps:not(.long) li")].map((li) => li.textContent)).toEqual(["HeardTurbo", "EditedFormal", "Replacedin Mail"]);
  });

  it("a dictate row is unchanged (no ✎ chip)", async () => {
    mount();
    await flush();
    const r = rowOf(/Hi Sara/);
    expect(r.querySelector(".dk-meta .ins")).toBeNull();
    expect(r.querySelector(".dk-meta")).toHaveTextContent("Dictate");
  });

  it("the row Copy copies the result and is labelled so; a not-changed row copies the original", async () => {
    mount();
    await flush();
    const r = rowOf(/Could you please/);
    fireEvent.click(within(r).getByRole("button", { name: "Copy the result" }));
    await flush();
    expect(clip.copyText).toHaveBeenLastCalledWith("Could you please send me the file by tomorrow? Thank you.");
    const g = rowOf("ok thanks");
    fireEvent.click(within(g).getByRole("button", { name: "Copy the original" }));
    await flush();
    expect(clip.copyText).toHaveBeenLastCalledWith("ok thanks");
  });

  it("statuses with reasons: Copied, Not changed (guard / not an edit / no text model), Failed", async () => {
    mount();
    await flush();
    const stat = (t: RegExp | string) => rowOf(t).querySelector(".dk-stat")!.textContent;
    expect(stat(/Fix the unstyled Clear button/)).toBe("CopiedTerminal is copy-only · paste with ⌘V");
    expect(stat("ok thanks")).toBe("Not changedthe rewrite wasn't shorter · text unchanged");
    expect(stat("Flight lands 06:40 local")).toBe("Not changednot an edit · text unchanged");
    expect(stat("their going to the meeting tomorow")).toBe("Not changedno text model · text unchanged");
    expect(stat("Thanks for the update")).toBe("Failedno instruction heard · text unchanged");
    expect(rowOf("ok thanks").querySelector(".dk-stat .schip")).toHaveClass("warn");
    expect(rowOf("Thanks for the update").querySelector(".dk-stat .schip")).toHaveClass("bad");
  });

  it("RTL: an Arabic result is drawn right-to-left, the English instruction is not", async () => {
    mount();
    await flush();
    const r = rowOf("نشوفك في المحطة الساعة ستة");
    expect(r.querySelector(".dk-txt")).toHaveAttribute("dir", "rtl");
    expect(r.querySelector(".dk-meta")).toHaveTextContent("Edit · Translate → Arabic");
    open(r);
    expect(dd(r, "Result").querySelector(".dk-t")).toHaveAttribute("dir", "rtl");
    expect(dd(r, "Original").querySelector(".dk-t")).not.toHaveAttribute("dir");
  });
});

describe("#74-1 A opened", () => {
  it("Instruction (+ op tag) · Original + Copy · Result + replaced + Copy · Steps · Take", async () => {
    mount();
    await flush();
    const r = rowOf(/Could you please/);
    open(r);
    expect([...details(r).querySelectorAll(".kv dt")].map((d) => d.textContent)).toEqual(["Instruction", "Original", "Result", "Steps", "Take"]);
    expect(dd(r, "Instruction")).toHaveTextContent("“make it formal”Formal");
    expect(dd(r, "Instruction").querySelector(".dk-op")).toHaveTextContent("Formal");
    expect(within(dd(r, "Instruction")).queryByRole("button")).toBeNull();
    expect(dd(r, "Result").querySelector(".dk-tag")).toHaveTextContent("replaced");
    fireEvent.click(within(dd(r, "Original")).getByRole("button", { name: "Copy the original" }));
    await flush();
    expect(clip.copyText).toHaveBeenLastCalledWith("hey can u send me the file by tmrw thx");
    fireEvent.click(within(dd(r, "Result")).getByRole("button", { name: "Copy the result" }));
    await flush();
    expect(clip.copyText).toHaveBeenLastCalledWith("Could you please send me the file by tomorrow? Thank you.");
    expect(dd(r, "Steps")).toHaveTextContent("Replacedin Mail with ⌘V — ⌘Z in Mail brings the original back");
    expect(dd(r, "Take")).toHaveTextContent("Mail · Whisper Dictate 0.1.0 on Mac · 1.6 s instruction audio");
  });

  it("a copy is tagged copied (neutral)", async () => {
    mount();
    await flush();
    const r = rowOf(/Fix the unstyled/);
    open(r);
    expect(dd(r, "Result").querySelector(".dk-tag")).toHaveTextContent("copied");
    expect(dd(r, "Result").querySelector(".dk-tag")).toHaveClass("muted");
  });

  it("not changed: the Result row is the muted reason with no Copy; Re-run edit… is offered", async () => {
    mount();
    await flush();
    const r = rowOf("ok thanks");
    open(r);
    expect(dd(r, "Result")).toHaveTextContent("not changed — the rewrite wasn't shorter");
    expect(dd(r, "Result").querySelector(".dk-t")).toHaveClass("none");
    expect(within(dd(r, "Result")).queryByRole("button")).toBeNull();
    expect(within(details(r)).getByRole("button", { name: "Re-run edit…" })).toBeEnabled();
  });

  it("actions: Re-run edit… · Re-transcribe instruction… · Open recording · Delete — never Re-run clean-up", async () => {
    mount();
    await flush();
    const r = rowOf(/Could you please/);
    open(r);
    const acts = details(r).querySelector(".dk-dacts")!;
    expect([...acts.querySelectorAll("button, a")].map((b) => b.textContent)).toEqual(["Re-run edit…", "Re-transcribe instruction…", "Open recording", "Delete"]);
    expect(within(details(r)).getByRole("link", { name: "Open recording" })).toHaveAttribute("href", hrefFor.job(E_REPLACED.job_id));
    // the ⋯ menu: the same four
    fireEvent.click(within(r).getByRole("button", { name: "More for this dictation" }));
    const menu = screen.getByRole("menu", { name: "More for this dictation" });
    expect(within(menu).getAllByRole("menuitem").map((m) => m.textContent)).toEqual(["Re-run edit…", "Re-transcribe instruction…", "Open recording", "Delete"]);
  });

  it("no text model: Re-run needs a text model — a link to Text model", async () => {
    mount();
    await flush();
    const r = rowOf("their going to the meeting tomorow");
    open(r);
    expect(details(r)).toHaveTextContent("Re-run needs a text model — set one up in Text model");
    expect(within(details(r)).getByRole("link", { name: "set one up in Text model" })).toHaveAttribute("href", hrefFor.systemSection("text-model"));
    expect(dd(r, "Steps").querySelector(".dk-st.bad")).toHaveTextContent("Not edited");
  });

  it("the original wasn't kept: Re-run edit… is disabled and says why", async () => {
    const gone = editDict({ id: "gone", original: null, steps: E_GUARD.steps });
    mount({ lists: [list([gone])] });
    await flush();
    const r = rows()[0];
    open(r);
    expect(within(details(r)).getByRole("button", { name: "Re-run edit…" })).toBeDisabled();
    expect(details(r)).toHaveTextContent("Re-run edit needs the original text — it wasn't kept.");
  });
});

describe("#74 §3.4 Re-run edit… (copy only, never pasted)", () => {
  it("opens inline with the instruction editable; sends the edited instruction; the new result replaces the entry", async () => {
    const next: Dictation = {
      ...E_GUARD,
      text: { ...E_GUARD.text, instruction: "make it much shorter", edited: "ok", copy: "ok" },
      steps: { ...E_GUARD.steps, edit: { status: "ok", at: new Date().toISOString(), op: "shorter", model: "sample-7b-instruct", sec: 0.9, instruction: "make it much shorter" } },
      status: "ok",
    };
    let release!: (d: Dictation) => void;
    const rerun = vi.spyOn(api, "rerunEdit").mockImplementation(() => new Promise((r) => (release = r)));
    const paste = vi.spyOn(clip, "copyText");
    mount();
    await flush();
    let r = rowOf("ok thanks");
    open(r);
    fireEvent.click(within(details(r)).getByRole("button", { name: "Re-run edit…" }));
    const group = within(r).getByRole("group", { name: "Re-run edit" });
    const box = within(group).getByLabelText("Instruction") as HTMLInputElement;
    expect(box.value).toBe("make it shorter");
    expect(box).toHaveFocus();
    expect(group).toHaveTextContent("Runs on the original with the text model. Nothing is pasted — the new result replaces this one, ready to copy.");
    fireEvent.change(box, { target: { value: "  make it much shorter " } });
    fireEvent.click(within(group).getByRole("button", { name: "Re-run edit" }));
    await flush();
    expect(rerun).toHaveBeenCalledWith(E_GUARD.id, { instruction: "make it much shorter" });

    // Re-running: Editing, the old text stays, buttons disabled, aria-busy
    r = rowOf("ok thanks");
    expect(r).toHaveAttribute("aria-busy", "true");
    expect(r.querySelector(".dk-stat")).toHaveTextContent("Editingre-running on sample-7b-instruct");
    expect(dd(r, "Steps").querySelector(".dk-st.busy")).toHaveTextContent("Editing");
    expect(within(r).getByRole("group", { name: "Re-run edit" })).toHaveAttribute("aria-busy", "true");
    expect(within(details(r)).getByRole("button", { name: "Delete" })).toBeDisabled();
    expect(within(details(r)).getByRole("button", { name: "Re-transcribe instruction…" })).toBeDisabled();

    await act(async () => release(next));
    await flush();
    r = rows().find((x) => x.querySelector(".dk-txt")!.textContent === "ok")!;
    expect(r.querySelector(".dk-stat .schip")).toHaveTextContent("Edited");
    expect(within(r).queryByRole("group", { name: "Re-run edit" })).toBeNull();
    expect(within(details(r)).getByRole("button", { name: "Re-run edit…" })).toHaveFocus();
    expect(r.querySelector(".dk-meta .ins")).toHaveTextContent("“make it much shorter”");
    // nothing is pasted or copied by a re-run
    expect(paste).not.toHaveBeenCalled();
  });

  it("Escape and Cancel close it and return focus to the button; a blank instruction can't be sent", async () => {
    const rerun = vi.spyOn(api, "rerunEdit");
    mount();
    await flush();
    const r = rowOf("ok thanks");
    open(r);
    const btn = within(details(r)).getByRole("button", { name: "Re-run edit…" });
    fireEvent.click(btn);
    expect(btn).toHaveAttribute("aria-expanded", "true");
    const box = within(r).getByLabelText("Instruction");
    fireEvent.change(box, { target: { value: "   " } });
    expect(within(r).getByRole("button", { name: "Re-run edit" })).toBeDisabled();
    fireEvent.keyDown(box, { key: "Escape" });
    expect(within(r).queryByRole("group", { name: "Re-run edit" })).toBeNull();
    expect(btn).toHaveFocus();
    fireEvent.click(btn);
    fireEvent.click(within(r).getByRole("button", { name: "Cancel" }));
    expect(within(r).queryByRole("group", { name: "Re-run edit" })).toBeNull();
    expect(btn).toHaveFocus();
    expect(rerun).not.toHaveBeenCalled();
  });

  it("Enter submits; a refusal is said in words and the row stays open", async () => {
    vi.spyOn(api, "rerunEdit").mockRejectedValue(new ApiError(422, "x", "x", { code: "not_an_edit" }));
    mount();
    await flush();
    const r = rowOf("Flight lands 06:40 local");
    open(r);
    fireEvent.click(within(details(r)).getByRole("button", { name: "Re-run edit…" }));
    fireEvent.submit(within(r).getByRole("group", { name: "Re-run edit" }));
    await flush();
    expect(within(r).getByRole("alert")).toHaveTextContent("That isn't an edit — try “make it shorter”.");
    expect(within(r).getByRole("group", { name: "Re-run edit" })).toBeInTheDocument();
    expect(r.querySelector(".dk-stat .schip")).toHaveTextContent("Not changed");
  });

  it("a timeout says the edit took too long (not the clean-up words)", async () => {
    vi.spyOn(api, "rerunEdit").mockRejectedValue(new ApiError(504, "x", "x", { code: "timeout" }));
    mount();
    await flush();
    const r = rowOf("ok thanks");
    open(r);
    fireEvent.click(within(details(r)).getByRole("button", { name: "Re-run edit…" }));
    fireEvent.click(within(r).getByRole("button", { name: "Re-run edit" }));
    await flush();
    expect(within(r).getByRole("alert")).toHaveTextContent("The edit took too long — nothing was changed.");
  });
});

describe("#74 Re-transcribe instruction…", () => {
  it("re-transcribes the instruction only: no Clean up again tick, cleanup is never sent", async () => {
    const retx = vi.spyOn(api, "retranscribeDictation").mockResolvedValue(E_REPLACED);
    mount();
    await flush();
    const r = rowOf(/Could you please/);
    open(r);
    fireEvent.click(within(details(r)).getByRole("button", { name: "Re-transcribe instruction…" }));
    const group = within(r).getByRole("group", { name: "Re-transcribe instruction" });
    expect(within(group).queryByRole("checkbox")).toBeNull();
    expect(group).toHaveTextContent("Re-transcribes the instruction only — the edit is not run again.");
    fireEvent.click(within(group).getByRole("button", { name: "Re-transcribe" }));
    await flush();
    expect(retx).toHaveBeenCalledWith(E_REPLACED.id, { model: "large-v3", cleanup: false });
  });
  it("opening one inline row closes the other", async () => {
    mount();
    await flush();
    const r = rowOf(/Could you please/);
    open(r);
    fireEvent.click(within(details(r)).getByRole("button", { name: "Re-run edit…" }));
    fireEvent.click(within(details(r)).getByRole("button", { name: "Re-transcribe instruction…" }));
    expect(within(r).queryByRole("group", { name: "Re-run edit" })).toBeNull();
    expect(within(r).getByRole("group", { name: "Re-transcribe instruction" })).toBeInTheDocument();
  });
});

describe("#74-1 Mode filter and §3.4 empty state", () => {
  it("the Mode select offers All modes · Dictate · Translate · Edit; Edit asks ?mode=edit, shows Clear", async () => {
    const { get } = mount({ lists: [list([E_REPLACED, D1]), list([E_REPLACED])] });
    await flush();
    const sel = screen.getByRole("combobox", { name: "Mode" }) as HTMLSelectElement;
    expect([...sel.options].map((o) => o.text)).toEqual(["All modes", "Dictate", "Translate", "Edit", "Assistant"]); // #75-1
    expect(sel.value).toBe("");
    expect(screen.queryByRole("button", { name: "Clear" })).toBeNull();
    fireEvent.change(sel, { target: { value: "edit" } });
    await flush();
    expect(get).toHaveBeenLastCalledWith(expect.objectContaining({ mode: "edit" }));
    expect(location.hash).toBe("#/dictation?mode=edit");
    const clear = screen.getByRole("button", { name: "Clear" });
    expect(clear).toHaveClass("clr");
    fireEvent.click(clear);
    await flush();
    expect(location.hash).toBe("#/dictation");
  });

  it("a deep link #/dictation?mode=edit starts on Edit", async () => {
    const { get } = mount({ hash: "#/dictation?mode=edit", lists: [list([E_REPLACED])] });
    await flush();
    expect((screen.getByRole("combobox", { name: "Mode" }) as HTMLSelectElement).value).toBe("edit");
    expect(get).toHaveBeenCalledWith(expect.objectContaining({ mode: "edit" }));
  });

  it("Mode = Edit with none: ✎ No edits yet, the real key (⌃⌥E, never Ctrl+Alt+E), Clear filters", async () => {
    mount({ hash: "#/dictation?mode=edit", lists: [list([]), list([E_REPLACED])] });
    await flush();
    expect(screen.getByRole("heading", { name: "No edits yet" })).toBeInTheDocument();
    const p = screen.getByText(/Select some text in any app/);
    expect(p).toHaveTextContent("Select some text in any app, press ⌃⌥E and say how to change it — “make it formal”, “shorter”, “translate to Arabic”.");
    expect(within(p).getByText("⌃⌥E").tagName).toBe("B");
    expect(screen.queryByText(/Ctrl\+Alt\+E/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    await flush();
    expect(location.hash).toBe("#/dictation");
  });

  it("Linux spells the key its way; an app without the shortcut gets the generic words", async () => {
    mount({ hash: "#/dictation?mode=edit", lists: [list([])], platform: "linux", info: INFO({ platform: "linux", shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", edit: "Meta+Alt+E" } }) });
    await flush();
    expect(screen.getByText(/Select some text/)).toHaveTextContent("press Meta+Alt+E and say");
  });

  it("no published shortcut: 'your Edit selection shortcut'", async () => {
    mount({ hash: "#/dictation?mode=edit", lists: [list([])], info: INFO({ shortcuts: { dictate: "RightAlt", translate: "Ctrl+Alt+T" } }) });
    await flush();
    expect(screen.getByText(/Select some text/)).toHaveTextContent("press your Edit selection shortcut and say");
  });

  it("Edit plus another filter with nothing: the usual No dictations match", async () => {
    mount({ hash: "#/dictation?mode=edit&q=zzz", lists: [list([])] });
    await flush();
    expect(screen.getByRole("heading", { name: "No dictations match" })).toBeInTheDocument();
  });
});

describe("#74 item 9: the filter Clear is styled on every page with a filter row", () => {
  it("the .sfilt .clr rules are not scoped to #p-history", () => {
    expect(css).toMatch(/(^|\n)\.sfilt \.clr \{[^}]*margin-left: auto;[^}]*font-weight: 600;[^}]*color: var\(--muted\)/);
    expect(css).toMatch(/(^|\n)\.sfilt \.clr:focus-visible \{/);
    expect(css).not.toMatch(/#p-history \.sfilt \.clr \{/);
  });
  it("the #74 classes exist: the ✎ chip, the op tag, the muted tag, the re-run input; 44 px on a phone", () => {
    expect(css).toMatch(/\.dk-meta > \.ins \{/);
    expect(css).toMatch(/\.dk-op \{/);
    expect(css).toMatch(/\.dk-tag\.muted \{/);
    expect(css).toMatch(/\.dk-reedit input \{/);
    expect(css).toMatch(/@media \(max-width: 700px\) \{\s*\.dk-reedit label \{[^}]*\}\s*\.dk-reedit input \{ height: 44px/);
  });
});

describe("#74 phone (390 px)", () => {
  it("the chip stays first on the meta line; the Re-run row stacks (the retx phone rules apply to it)", async () => {
    mount();
    await flush();
    const r = rowOf(/Could you please/);
    expect(r.querySelector(".dk-meta")!.firstElementChild).toHaveClass("ins");
    open(r);
    fireEvent.click(within(details(r)).getByRole("button", { name: "Re-run edit…" }));
    expect(within(r).getByRole("group", { name: "Re-run edit" })).toHaveClass("dk-retx", "dk-reedit");
    // the phone stacking for .dk-retx (full-width label, 50/50 buttons, 44 px) covers it
    expect(css).toMatch(/\.dk-retx \.cb \{ width: 100%; \}/);
    expect(css).toMatch(/\.dk-retx \.cb \.btn \{ flex: 1; \}/);
    // the instruction chip may wrap rather than push the row wider
    expect(css).toMatch(/\.dk-meta > \.ins \{[^}]*overflow-wrap: anywhere/);
  });
});

it("keeps the page's text-first column: an edit's Copy button exists for every edit with text", async () => {
  mount({ lists: [list([E_REPLACED, E_TERMINAL, E_GUARD, E_NOT_EDIT, E_NO_MODEL, E_ARABIC])] });
  await flush();
  await waitFor(() => expect(rows()).toHaveLength(6));
  for (const r of rows()) expect(within(r).getByRole("button", { name: /^Copy the (result|original)$/ })).toBeInTheDocument();
});
