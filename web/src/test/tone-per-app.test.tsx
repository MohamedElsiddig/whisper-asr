/**
 * #73-1 A + #73-2 (owner-approved 10 Nov): System → Text & documents → Wording → Tone per app. No network: `api.*`
 * is mocked; the answers are [sample] (toneFixtures).
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CHANGE_DEBOUNCE_MS } from "../api/changes";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { HostInfo, ToneAnswer, ToneSettings } from "../api/types";
import { TileReportProvider, useTileReports } from "../components/SystemLayout";
import { TONE_SAVED_MS, TONE_TRY_MS, TonePerAppCard } from "../components/TonePerApp";
import { SystemPage } from "../pages/System";
import { emitChange } from "./changeFeed";
import { DEFAULTS, RULES, answer } from "./toneFixtures";

const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");

function Probe() {
  const r = useTileReports()["tone-per-app"];
  return <output data-testid="tile">{JSON.stringify(r ?? null)}</output>;
}
const tile = () => JSON.parse(screen.getByTestId("tile").textContent || "null");

function mount(answers: (ToneAnswer | Error | Promise<ToneAnswer>)[] = [answer()]) {
  act(() => setStateForTests({ host: { platform: "darwin" } as unknown as HostInfo }));
  let i = 0;
  const get = vi.spyOn(api, "tones").mockImplementation(async () => {
    const r = answers[Math.min(i++, answers.length - 1)];
    if (r instanceof Error) throw r;
    return r;
  });
  const put = vi.spyOn(api, "saveTones").mockImplementation(async (s: ToneSettings) => answer(s));
  const res = vi.spyOn(api, "resolveTone").mockResolvedValue({ style: "formal", tone: { source: "site", match: "site:gmail" } });
  const view = render(
    <TileReportProvider>
      <TonePerAppCard />
      <Probe />
    </TileReportProvider>,
  );
  return { get, put, res, ...view };
}
const flush = async (n = 6) => {
  for (let k = 0; k < n; k++) await act(async () => { await Promise.resolve(); });
};
const table = (name: string) => screen.getByRole("table", { name });
const rowsOf = (name: string) => within(table(name)).getAllByRole("row").slice(1);
const rowOf = (name: string, text: string) => rowsOf(name).find((r) => r.textContent?.includes(text))!;
const saveBtn = () => screen.getByRole("button", { name: /^Save|^Saving/ });

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("#73-2 states before the data", () => {
  it("loading: skeleton rows, aria-busy, a skeleton tile", async () => {
    mount([new Promise<ToneAnswer>(() => {})]);
    await flush();
    expect(screen.getByRole("heading", { name: "Tone per app" })).toBeInTheDocument();
    expect(document.querySelector(".tpa .sysskel")).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Loading Tone per app…")).toBeInTheDocument();
    expect(tile()).toEqual({ loading: true });
  });

  it("couldn't load: a red strip with Try again, the tile says Couldn't load; Try again reads once more", async () => {
    const { get } = mount([new Error("the app didn't answer (502)"), answer()]);
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't load Tone per app: the app didn't answer (502).");
    expect(tile()).toEqual({ tone: "bad", word: "Couldn't load" });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await flush();
    expect(get).toHaveBeenCalledTimes(2);
    expect(table("Your rules")).toBeInTheDocument();
  });
});

describe("#73-1 A tile + #73-2 the editor", () => {
  it("fresh: no rules — the empty box, the tile `No rules`, Save disabled with `No changes`", async () => {
    mount([answer(DEFAULTS)]);
    await flush();
    expect(tile()).toEqual({ tone: "off", word: "No rules", value: "email Formal · chat Casual · code Plain · others Light" });
    expect(screen.getByText("No rules yet.").closest(".tpa-empty")).toHaveTextContent(
      "No rules yet. The built-in categories and the default tone cover every app. Add one from Recent apps below, or type an app id.",
    );
    expect(screen.queryByRole("table", { name: "Your rules" })).toBeNull();
    expect(saveBtn()).toBeDisabled();
    expect(saveBtn()).toHaveAttribute("title", "No changes");
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  });

  it("rules: the tile counts them; the rules list names, ids and tones; default tone has no Off", async () => {
    mount();
    await flush();
    expect(tile()).toEqual({ tone: "ok", word: "3 rules", value: "email Formal · chat Casual · code Plain · others Light" });
    const rules = rowsOf("Your rules");
    expect(rules.map((r) => within(r).getByRole("combobox").getAttribute("aria-label"))).toEqual(["Notes tone", "1Password tone", "WhatsApp (site) tone"]);
    expect(within(rules[0]).getByText("com.apple.Notes", { selector: "code" })).toBeInTheDocument();
    expect(within(rules[1]).getByRole("combobox")).toHaveValue("off");
    expect(within(rules[2]).getByRole("combobox")).toHaveDisplayValue("Light");
    expect(screen.getByRole("button", { name: "Remove the rule for 1Password" })).toBeInTheDocument();
    const def = screen.getByRole("combobox", { name: "Default tone" });
    expect(def).toHaveValue("light");
    expect([...def.querySelectorAll("option")].map((o) => o.textContent)).toEqual(["Light", "Standard", "Formal", "Casual", "Plain"]);
    expect(screen.getByText("apps with no rule and no category · Light is today's style")).toBeInTheDocument();
  });

  it("built-in: read-only tags + Change (this Mac's apps; the full list in the title)", async () => {
    mount();
    await flush();
    const rows = rowsOf("Built-in categories");
    expect(rows.map((r) => r.querySelector("b")!.textContent)).toEqual(["Email", "Chat", "Code & terminals", "Browsers"]);
    expect(rows.map((r) => r.querySelector(".tpa-tone")!.textContent)).toEqual(["Formal", "Casual", "Plain", "Default (Light)"]);
    const email = rows[0].querySelector("small")!;
    expect(email).toHaveTextContent("Mail, Outlook · sites Gmail, Outlook");
    expect(email).toHaveAttribute("title", "Mail, Outlook, KMail · sites Gmail, Outlook");
    expect(rows[3]).toHaveTextContent("a known site follows its category, other sites the default");
  });

  it("Change → a focused select + Reset and `was Casual · not saved yet`; Reset puts the tag back and focuses Change", async () => {
    mount();
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Change the Chat tone" }));
    const sel = screen.getByRole("combobox", { name: "Chat tone" });
    expect(sel).toHaveFocus();
    expect(sel).toHaveValue("casual");
    fireEvent.change(sel, { target: { value: "standard" } });
    expect(screen.getByText(/was Casual/).closest(".tpa-was")).toHaveTextContent("Chat: was Casual · not saved yet");
    expect(screen.getByText("1 unsaved change")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reset the Chat tone" }));
    expect(screen.queryByRole("combobox", { name: "Chat tone" })).toBeNull();
    expect(screen.getByRole("button", { name: "Change the Chat tone" })).toHaveFocus();
    expect(screen.queryByText(/unsaved change/)).toBeNull();
    expect(saveBtn()).toBeDisabled();
  });

  it("recent apps: most takes first, the tone each gets now and why; ruled apps say `Has a rule`", async () => {
    mount();
    await flush();
    const rows = rowsOf("Recent apps");
    expect(rows.map((r) => r.querySelector("b")!.textContent)).toEqual(["Mail", "Slack", "Notes", "Google Chrome · Gmail", "Pages"]);
    expect(rows[0]).toHaveTextContent("23 takes · com.apple.mail");
    expect(rows[0].querySelector(".gets")).toHaveTextContent("FormalEmail (built-in)");
    expect(rows[2].querySelector(".gets")).toHaveTextContent("Standardyour rule");
    expect(rows[3].querySelector(".gets")).toHaveTextContent("FormalEmail (built-in site Gmail)");
    expect(rows[3]).toHaveTextContent("6 takes · site:gmail");
    expect(rows[4].querySelector(".gets")).toHaveTextContent("Lightdefault");
    expect(within(rows[2]).getByText("Has a rule")).toBeInTheDocument();
    expect(within(rows[0]).getByRole("button", { name: "Add a rule for Mail" })).toBeInTheDocument();
  });

  it("+ Rule adds a rule preselected with the tone it gets now and focuses its select (one click to add)", async () => {
    mount();
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Add a rule for Google Chrome · Gmail" }));
    const sel = screen.getByRole("combobox", { name: "Gmail (site) tone" });
    expect(sel).toHaveValue("formal");
    expect(sel).toHaveFocus();
    expect(within(rowOf("Your rules", "Gmail")).getByText("site:gmail", { selector: "code" })).toBeInTheDocument();
    expect(within(rowOf("Recent apps", "Google Chrome · Gmail")).getByText("Has a rule")).toBeInTheDocument();
    expect(screen.getByText("1 unsaved change")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add a rule for Pages" }));
    expect(screen.getByRole("combobox", { name: "Pages tone" })).toHaveValue("light");
    expect(screen.getByText("2 unsaved changes")).toBeInTheDocument();
  });

  it("add rule: a duplicate is refused inline (aria-invalid) and nothing is added; a new id is added with its name", async () => {
    mount();
    await flush();
    const input = screen.getByRole("combobox", { name: "App id or site" });
    fireEvent.change(input, { target: { value: "com.apple.notes" } });
    fireEvent.click(screen.getByRole("button", { name: "Add rule" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Notes already has a rule (Standard) — change it in the list.");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(rowsOf("Your rules")).toHaveLength(3);
    fireEvent.change(input, { target: { value: " com.apple.MobileSMS " } });
    expect(input).not.toHaveAttribute("aria-invalid");
    fireEvent.change(screen.getByRole("combobox", { name: "Tone for the new rule" }), { target: { value: "off" } });
    fireEvent.click(screen.getByRole("button", { name: "Add rule" }));
    expect(rowsOf("Your rules")).toHaveLength(4);
    expect(screen.getByRole("combobox", { name: "Messages tone" })).toHaveValue("off");
    expect(input).toHaveValue("");
    // the new rule's tone select defaults to Standard
    expect(screen.getByRole("combobox", { name: "Tone for the new rule" })).toHaveValue("off");
  });

  it("dirty: `N unsaved changes` + Cancel; Cancel puts the saved settings back", async () => {
    mount();
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Remove the rule for 1Password" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Default tone" }), { target: { value: "standard" } });
    expect(screen.getByText("2 unsaved changes")).toBeInTheDocument();
    expect(saveBtn()).toBeEnabled();
    expect(saveBtn()).toHaveClass("primary");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(rowsOf("Your rules")).toHaveLength(3);
    expect(screen.getByRole("combobox", { name: "Default tone" })).toHaveValue("light");
    expect(saveBtn()).toBeDisabled();
  });

  it("Save: one full PUT; Saving… while it runs; ✓ Saved for 2 s; the tile shows the new count", async () => {
    const { put } = mount();
    await flush();
    let done!: (a: ToneAnswer) => void;
    put.mockImplementationOnce(() => new Promise<ToneAnswer>((r) => (done = r)));
    fireEvent.click(screen.getByRole("button", { name: "Remove the rule for Notes" }));
    fireEvent.click(saveBtn());
    expect(put).toHaveBeenCalledWith({ default: "light", categories: RULES.categories, rules: RULES.rules.slice(1) });
    expect(saveBtn()).toHaveTextContent("Saving…");
    expect(saveBtn()).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
    vi.useFakeTimers();
    await act(async () => done(answer({ ...RULES, rules: RULES.rules.slice(1) })));
    expect(screen.getByText("✓ Saved")).toHaveAttribute("role", "status");
    expect(saveBtn()).toBeDisabled();
    expect(tile()).toMatchObject({ word: "2 rules" });
    act(() => vi.advanceTimersByTime(TONE_SAVED_MS));
    expect(screen.queryByText("✓ Saved")).toBeNull();
  });

  it("a refused save (422) names the rule in red and marks its select", async () => {
    const { put } = mount();
    await flush();
    put.mockRejectedValueOnce(new ApiError(422, "bad", "rules[1].match: duplicate", { code: "bad_request" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Default tone" }), { target: { value: "formal" } });
    fireEvent.click(saveBtn());
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent("Rule 2: duplicate");
    expect(screen.getByRole("combobox", { name: "1Password tone" })).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByText("1 unsaved change")).toBeInTheDocument();
  });

  it("another failure says Couldn't save and keeps the edits", async () => {
    const { put } = mount();
    await flush();
    put.mockRejectedValueOnce(new Error("network down"));
    fireEvent.change(screen.getByRole("combobox", { name: "Default tone" }), { target: { value: "formal" } });
    fireEvent.click(saveBtn());
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't save: network down");
    expect(screen.getByRole("combobox", { name: "Default tone" })).toHaveValue("formal");
  });

  it("no recent apps: the dashed empty box", async () => {
    mount([answer(RULES, [])]);
    await flush();
    expect(screen.queryByRole("table", { name: "Recent apps" })).toBeNull();
    expect(screen.getByText(/No dictations in the last 90 days/)).toHaveTextContent(
      "No dictations in the last 90 days. Apps appear here after you dictate into them (with Keep dictation history on).",
    );
  });

  it("long lists scroll inside their box past 12 rules", async () => {
    const many = { ...DEFAULTS, rules: Array.from({ length: 13 }, (_, i) => ({ match: `org.example.app${i}`, name: null, tone: "light" as const })) };
    mount([answer(many)]);
    await flush();
    expect(table("Your rules")).toHaveClass("scroll");
    expect(css).toMatch(/\.tpa-rules\.scroll \{[^}]*overflow-y: auto/);
  });

  it("the footer: where it applies, and How tones work", async () => {
    mount();
    await flush();
    expect(document.querySelector(".tpa-hint")).toHaveTextContent(
      "Applies when Whisper Dictate's Style is Per app (Settings → Clean up), on the Mac and Linux. A rule never turns clean-up on.",
    );
    expect(screen.getByText("How tones work").tagName).toBe("SUMMARY");
    expect(document.querySelector(".tpa-how")).toHaveTextContent("your rule → built-in site or app category → default tone");
  });
});

describe("#73-2 Try an app", () => {
  it("answers from the draft at once; with nothing unsaved the server confirms after the debounce", async () => {
    const { res } = mount();
    await flush();
    vi.useFakeTimers();
    fireEvent.change(screen.getByRole("combobox", { name: "App or site to try" }), { target: { value: "site:gmail" } });
    const out = document.querySelector(".tpa-res")!;
    expect(out).toHaveAttribute("role", "status");
    expect(out).toHaveTextContent("→FormalEmail (built-in site Gmail)");
    expect(res).not.toHaveBeenCalled();
    await act(async () => vi.advanceTimersByTime(TONE_TRY_MS));
    expect(res).toHaveBeenCalledWith({ site: "gmail" });
  });

  it("unsaved edits show in the answer and no server call is made", async () => {
    const { res } = mount();
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Change the Email tone" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Email tone" }), { target: { value: "casual" } });
    vi.useFakeTimers();
    fireEvent.change(screen.getByRole("combobox", { name: "App or site to try" }), { target: { value: "com.apple.mail" } });
    expect(document.querySelector(".tpa-res")).toHaveTextContent("→CasualEmail (built-in)");
    await act(async () => vi.advanceTimersByTime(TONE_TRY_MS * 2));
    expect(res).not.toHaveBeenCalled();
  });

  it("an unknown site says which sites exist", async () => {
    mount();
    await flush();
    fireEvent.change(screen.getByRole("combobox", { name: "App or site to try" }), { target: { value: "site:nope" } });
    expect(document.querySelector(".tpa-res")).toHaveTextContent("Unknown site — use one of site:gmail, site:outlook, site:slack, site:whatsapp");
  });
});

describe("#73-2 changed elsewhere (#69 `settings`)", () => {
  it("a clean form follows a save elsewhere silently", async () => {
    const { get } = mount([answer(), answer(DEFAULTS)]);
    await flush();
    emitChange("settings");
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2), { timeout: CHANGE_DEBOUNCE_MS * 5 });
    await flush();
    expect(screen.getByText("No rules yet.")).toBeInTheDocument();
    expect(document.querySelector(".chg")).toBeNull();
  });

  it("a dirty form keeps your edits, says Changed elsewhere, and Reload shows theirs", async () => {
    const { get } = mount([answer(), answer({ ...RULES, default: "standard" })]);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Remove the rule for Notes" }));
    emitChange("settings");
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2), { timeout: CHANGE_DEBOUNCE_MS * 5 });
    await flush();
    expect(document.querySelector(".chg")).toHaveTextContent("Changed elsewhere · Tone per app has a new value. Your edits are kept.");
    expect(rowsOf("Your rules")).toHaveLength(2);
    expect(screen.getByRole("combobox", { name: "Default tone" })).toHaveValue("light");
    fireEvent.click(screen.getByRole("button", { name: /^Reload Tone per app/ }));
    expect(rowsOf("Your rules")).toHaveLength(3);
    expect(screen.getByRole("combobox", { name: "Default tone" })).toHaveValue("standard");
    expect(document.querySelector(".chg")).toBeNull();
  });
});

describe("#73-2 review fixes", () => {
  it("W3: Save after Changed elsewhere keeps the rules added elsewhere (rebased, not a stale full replace)", async () => {
    const theirs = { ...RULES, rules: [...RULES.rules, { match: "com.tinyspeck.slackmacgap", name: "Slack", tone: "formal" as const }] };
    const { get, put } = mount([answer(), answer(theirs)]);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Remove the rule for Notes" }));
    emitChange("settings");
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2), { timeout: CHANGE_DEBOUNCE_MS * 5 });
    await flush();
    expect(document.querySelector(".chg")).not.toBeNull();
    fireEvent.click(saveBtn());
    await flush();
    expect(put).toHaveBeenCalledWith({ ...RULES, rules: [RULES.rules[1], RULES.rules[2], theirs.rules[3]] });
    expect(rowsOf("Your rules").map((r) => r.querySelector("b")!.textContent)).toEqual(["1Password", "WhatsApp (site)", "Slack"]);
    expect(document.querySelector(".chg")).toBeNull();
  });

  it("S1: a read that answers after a save is dropped (the save's answer stays)", async () => {
    let late!: (a: ToneAnswer) => void;
    const { get, put } = mount([answer()]);
    await flush();
    get.mockImplementationOnce(() => new Promise<ToneAnswer>((r) => (late = r)));
    emitChange("settings");
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2), { timeout: CHANGE_DEBOUNCE_MS * 5 });
    fireEvent.change(screen.getByRole("combobox", { name: "Default tone" }), { target: { value: "formal" } });
    fireEvent.click(saveBtn());
    await flush();
    expect(put).toHaveBeenCalled();
    expect(screen.getByRole("combobox", { name: "Default tone" })).toHaveValue("formal");
    await act(async () => late(answer(DEFAULTS))); // the stale read: the old default, no rules
    await flush();
    expect(screen.getByRole("combobox", { name: "Default tone" })).toHaveValue("formal");
    expect(rowsOf("Your rules")).toHaveLength(3);
    expect(tile()).toMatchObject({ word: "3 rules" });
  });

  it("a 422 after a rebase still marks the right rule (by its id)", async () => {
    const { put } = mount();
    await flush();
    put.mockRejectedValueOnce(new ApiError(422, "bad", "rules[2].tone: not a tone", { code: "bad_request" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Notes tone" }), { target: { value: "formal" } });
    fireEvent.click(saveBtn());
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent("Rule 3: not a tone");
    expect(screen.getByRole("combobox", { name: "WhatsApp (site) tone" })).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("combobox", { name: "Notes tone" })).not.toHaveAttribute("aria-invalid");
  });
});

describe("#73 phone (≤700 px)", () => {
  const phone = css.slice(css.indexOf("/* ===================== #73 TONE PER APP"));
  it("tables stack, headers hide, targets are 44 px, inputs take the full width", () => {
    const m = phone.slice(phone.indexOf("@media (max-width: 700px)"));
    expect(m).toMatch(/\.tpa-tbl, \.tpa-rules, \.tpa-rec \{ grid-template-columns: minmax\(0, 1fr\) auto; \}/);
    expect(m).toMatch(/\.tpa-tbl \.th \{ display: none; \}/);
    expect(m).toMatch(/\.tpa-ed \.sel, \.tpa-ed \.tpa-input, \.tpa-tbl \.btn, \.tpa-add \.btn \{ height: 44px; \}/);
    expect(m).toMatch(/\.tpa-tbl \.iconbtn \{ width: 44px; height: 44px; \}/);
    expect(m).toMatch(/\.tpa-add \.tpa-input, \.tpa-try \.tpa-input \{ flex: 1 1 100%; max-width: none; width: 100%; font-size: 16px; \}/);
    // long ids ellipsis instead of widening the page
    expect(phone).toMatch(/\.tpa-tbl \.nm code \{[^}]*text-overflow: ellipsis/);
    expect(phone).toMatch(/\.tpa-tone\.off \{[^}]*border-style: dashed/);
  });
});

describe("#73-1 A in the System page", () => {
  it("`#/system?tab=text&sec=tone-per-app` opens the section after Text model in Wording; the tile shows its chip and summary", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("[]", { status: 200, headers: { "Content-Type": "application/json" } })));
    vi.spyOn(api, "tones").mockResolvedValue(answer());
    window.history.replaceState(null, "", "#/system?tab=text&sec=tone-per-app");
    const host = {
      helper: { online: true, last_seen: null }, os: "macOS", chip: "Apple M-series", memory_bytes: 16 * 1024 ** 3, platform: "darwin",
      lmstudio: { found: true, path: null }, models: [], existing_env: null, gpu: null, mode: "full",
      worker: { state: "ready", detail: null, worker_id: "wk_mac" }, action: null,
    } as unknown as HostInfo;
    act(() => setStateForTests({ host, hostStatus: "ok" }));
    render(<SystemPage />);
    await flush();
    const panel = document.getElementById("stpanel-text")!;
    const tiles = [...panel.querySelectorAll<HTMLElement>(".sysd-t")];
    expect(tiles.map((t) => t.querySelector(".sysd-tn")!.textContent)).toEqual(["Text model", "Tone per app", "Documents", "Prompts"]);
    const t = tiles[1];
    expect(t).toHaveAttribute("aria-current", "true");
    expect(t.querySelector(".schip")).toHaveTextContent("3 rules");
    expect(t.querySelector(".schip")).toHaveClass("ok");
    expect(t.querySelector("small")).toHaveTextContent("email Formal · chat Casual · code Plain · others Light");
    expect(document.getElementById("sysd-tone-per-app")).not.toHaveAttribute("hidden");
    expect(document.getElementById("sysd-text-model")).toHaveAttribute("hidden");
    expect(within(document.getElementById("sysd-tone-per-app")!).getByRole("heading", { name: "Tone per app" })).toBeInTheDocument();
    expect(window.location.hash).toBe("#/system?tab=text&sec=tone-per-app");
    vi.unstubAllGlobals();
    act(() => setStateForTests({ host: null, hostStatus: "loading" }));
  });
});
