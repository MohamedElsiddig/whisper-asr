import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { emitChange } from "./changeFeed";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { setStateForTests } from "../api/store";
import type { VocabularyTerm } from "../api/types";
import { VocabularyCard } from "../components/Vocabulary";
import {
  MAX_IMPORT_TERMS,
  VOCAB_PREFIX,
  normalizeVocabulary,
  planImport,
  promptBudget,
  skippedCount,
} from "../lib/vocabulary";
import { SystemPage } from "../pages/System";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const term = (id: string, name: string, o: Partial<VocabularyTerm> = {}): VocabularyTerm => ({
  id, term: name, kind: null, lang: null, enabled: true, ...o,
});

const A = term("a", "Nawaf Al-Harbi", { kind: "person", lang: "en" });
const B = term("b", "نواف بن سعد الحربي", { kind: "person", lang: "ar" });
const C = term("c", "Hala", { enabled: false });

type Route = (init?: RequestInit) => Response | Promise<Response>;

/** Stub fetch per `METHOD path`; everything else answers `[]` (the other System cards load too). */
function stub(routes: Record<string, Route> = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    const hit = routes[`${method} ${url}`];
    if (hit) return hit(init);
    return json([]);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** `GET /api/vocabulary` as the backend builds it (same terms-only rule as promptBudget). */
const list = (terms: VocabularyTerm[], budget = 550, on = true): Route => () => {
  const b = promptBudget(terms, budget, on);
  return json({ terms, chars_used: b.chars, budget, omitted: b.omitted.size, not_sent_ids: [...b.omitted], on });
};

const body = (init?: RequestInit) => JSON.parse(String(init?.body));

beforeEach(() => {
  localStorage.clear();
  window.history.replaceState(null, "", "#/");
});

afterEach(() => {
  vi.unstubAllGlobals();
  act(() => setStateForTests({ workers: null, host: null, hostStatus: "loading" }));
});

describe("Vocabulary card states (change 33)", () => {
  it("shows the loading state with the actions disabled and no meter", () => {
    stub({ "GET /api/vocabulary": () => new Promise<Response>(() => {}) });
    render(<VocabularyCard />);
    expect(screen.getByText("Loading vocabulary…")).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("button", { name: "Add" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
    expect(screen.getByRole("button", { name: /^Export/ })).toBeDisabled();
    expect(screen.getByLabelText("Filter terms")).toBeDisabled();
    expect(document.querySelector(".voc-bar")).toBeNull();
  });

  it("shows the error state inside the card and recovers with Retry", async () => {
    let calls = 0;
    stub({
      "GET /api/vocabulary": () => (++calls === 1 ? json({ error: "boom" }, 500) : list([A])()),
    });
    render(<VocabularyCard />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't load the vocabulary.");
    // the rest of the page is untouched: the header still exists
    expect(screen.getByRole("heading", { name: "Dictionary" })).toBeInTheDocument();
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Nawaf Al-Harbi")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows the first-visit empty state with no meter", async () => {
    stub();
    render(<VocabularyCard />);
    expect(await screen.findByText("No terms yet")).toBeInTheDocument();
    expect(screen.getByText("Add names or words Whisper gets wrong — people, products, places.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Paste a list…" })).toBeInTheDocument();
    expect(document.querySelector(".voc-bar")).toBeNull();
  });

  it("renders the loaded list, the meter and each term's hint", async () => {
    stub({ "GET /api/vocabulary": list([A, B, C]) });
    render(<VocabularyCard />);
    expect(await screen.findByText("Nawaf Al-Harbi")).toBeInTheDocument();
    const used = promptBudget([A, B, C]).chars;
    const meter = screen.getByRole("img", { name: `${used} of 550 characters used for the Whisper prompt` });
    expect(meter).toHaveClass("voc-bar");
    expect(document.querySelector(".voc-bt")).toHaveTextContent(`${used} / 550 characters used for the Whisper prompt`);
    expect(screen.getByText("person · en")).toBeInTheDocument();
    expect(screen.getByText("Nawaf Al-Harbi")).not.toHaveAttribute("lang");
    expect(screen.getByText("نواف بن سعد الحربي")).toHaveAttribute("lang", "ar");
    // off = dimmed row (not colour-only: the switch is unchecked too)
    const off = screen.getByRole("checkbox", { name: "Send “Hala” in the prompt" });
    expect(off).not.toBeChecked();
    expect(off.closest("li")).toHaveClass("off");
    expect(document.querySelector(".voc-list")!.tagName).toBe("UL");
    expect(document.querySelector("table.voc")).toBeNull();
  });

  it("marks the terms past the cap and the meter button filters to them", async () => {
    const long1 = term("l1", "A".repeat(280));
    const long2 = term("l2", "B".repeat(280));
    const short = term("l3", "NEOM");
    stub({ "GET /api/vocabulary": list([long1, long2, short]) });
    render(<VocabularyCard />);
    expect(await screen.findByText("NEOM")).toBeInTheDocument();
    const cut = screen.getByRole("button", { name: "2 terms won't fit" });
    expect(screen.getAllByText("not sent")).toHaveLength(2);
    fireEvent.click(cut);
    expect(screen.getByText("2 not sent")).toBeInTheDocument();
    expect(screen.queryByText(long1.term)).toBeNull();
    expect(screen.getByText(long2.term)).toBeInTheDocument();
    expect(screen.getByText("NEOM")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Back to all" }));
    expect(screen.getByText(long1.term)).toBeInTheDocument();
  });

  it("says vocabulary is off, with a 0 meter and no 'not sent' chips", async () => {
    stub({ "GET /api/vocabulary": list([A, B], 550, false) });
    render(<VocabularyCard />);
    expect(await screen.findByText("Nawaf Al-Harbi")).toBeInTheDocument();
    expect(document.querySelector(".voc-bt")).toHaveTextContent("0 / 550 characters used for the Whisper prompt");
    expect(screen.getByRole("img", { name: "0 of 550 characters used for the Whisper prompt" })).toBeInTheDocument();
    expect(screen.getByText("Vocabulary is off in Settings, so nothing is sent and the meter stays at 0.")).toBeInTheDocument();
    expect(screen.getByText("Vocabulary is off in Settings — saved terms are kept but not sent.")).toBeInTheDocument();
    expect(screen.queryByText(/Sent with every final transcript/)).toBeNull();
    expect(screen.queryByText("not sent")).toBeNull();
    expect(screen.queryByRole("button", { name: /won't fit/ })).toBeNull();
  });

  it("filters by text and clears, and says when nothing matches", async () => {
    stub({ "GET /api/vocabulary": list([A, B]) });
    render(<VocabularyCard />);
    expect(await screen.findByText("Nawaf Al-Harbi")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Filter terms"), { target: { value: "نواف" } });
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
    expect(screen.queryByText("Nawaf Al-Harbi")).toBeNull();
    fireEvent.change(screen.getByLabelText("Filter terms"), { target: { value: "zz" } });
    expect(screen.getByText("No terms match “zz”.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear filter" }));
    expect(screen.getByText("Nawaf Al-Harbi")).toBeInTheDocument();
  });
});

describe("Vocabulary actions", () => {
  it("adds a term with one field and one button", async () => {
    const fetchMock = stub({
      "POST /api/vocabulary": () => json(term("new", "Qimam Platform"), 201),
    });
    render(<VocabularyCard />);
    await screen.findByText("No terms yet");
    const input = screen.getByLabelText("New term");
    fireEvent.change(input, { target: { value: "  Qimam Platform " } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText("Qimam Platform")).toBeInTheDocument();
    expect(input).toHaveValue("");
    const call = fetchMock.mock.calls.find(([u, i]) => String(u) === "/api/vocabulary" && (i as RequestInit)?.method === "POST");
    expect(body(call![1])).toEqual({ term: "Qimam Platform" });
  });

  it("toggles a term off with the row switch", async () => {
    const fetchMock = stub({
      "GET /api/vocabulary": list([A]),
      "PATCH /api/vocabulary/a": () => json({ ...A, enabled: false }),
    });
    render(<VocabularyCard />);
    const sw = await screen.findByRole("checkbox", { name: "Send “Nawaf Al-Harbi” in the prompt" });
    fireEvent.click(sw);
    expect(sw).not.toBeChecked();
    expect(sw.closest("li")).toHaveClass("off");
    await waitFor(() => expect(fetchMock.mock.calls.some(([, i]) => (i as RequestInit)?.method === "PATCH")).toBe(true));
    const call = fetchMock.mock.calls.find(([, i]) => (i as RequestInit)?.method === "PATCH");
    expect(body(call![1])).toEqual({ enabled: false });
  });

  it("deletes immediately and restores from its own 8 s Undo bar", async () => {
    const fetchMock = stub({
      "GET /api/vocabulary": list([A, B]),
      "PATCH /api/vocabulary/a": (init) => json({ ...A, deleted: body(init).deleted }),
    });
    render(<VocabularyCard />);
    expect(await screen.findByText("Nawaf Al-Harbi")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete “Nawaf Al-Harbi”" }));
    expect(screen.queryByText("Nawaf Al-Harbi")).toBeNull();
    const bar = screen.getByRole("status");
    expect(bar).toHaveTextContent("Removed “Nawaf Al-Harbi”");
    await waitFor(() => expect(body(fetchMock.mock.calls.find(([, i]) => (i as RequestInit)?.method === "PATCH")![1])).toEqual({ deleted: true }));
    fireEvent.click(within(bar).getByRole("button", { name: /^Undo/ }));
    expect(screen.getByText("Nawaf Al-Harbi")).toBeInTheDocument();
    expect(screen.queryByText("Removed “Nawaf Al-Harbi”")).toBeNull();
    const patches = fetchMock.mock.calls.filter(([, i]) => (i as RequestInit)?.method === "PATCH");
    expect(body(patches[patches.length - 1][1])).toEqual({ deleted: false });
    // soft delete: the same row comes back by id — nothing is re-added
    expect(fetchMock.mock.calls.some(([u, i]) => String(u) === "/api/vocabulary" && (i as RequestInit)?.method === "POST")).toBe(false);
  });

  it("keeps one Undo bar per removed term, and restores each in prompt order", async () => {
    const fetchMock = stub({
      "GET /api/vocabulary": list([A, B]),
      "PATCH /api/vocabulary/a": () => new Response(null, { status: 204 }),
      "PATCH /api/vocabulary/b": () => new Response(null, { status: 204 }),
    });
    render(<VocabularyCard />);
    expect(await screen.findByText("Nawaf Al-Harbi")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete “Nawaf Al-Harbi”" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete “نواف بن سعد الحربي”" }));
    // the second delete must not replace the first: two bars, each with its own target
    const bars = screen.getAllByRole("status");
    expect(bars).toHaveLength(2);
    expect(bars[0]).toHaveTextContent("Removed “Nawaf Al-Harbi”");
    expect(bars[1]).toHaveTextContent("Removed “نواف بن سعد الحربي”");
    fireEvent.click(within(bars[1]).getByRole("button", { name: /^Undo/ }));
    expect(screen.getByText("نواف بن سعد الحربي")).toBeInTheDocument();
    const rest = screen.getAllByRole("status");
    expect(rest).toHaveLength(1);
    fireEvent.click(within(rest[0]).getByRole("button", { name: /^Undo/ }));
    expect(screen.getByText("Nawaf Al-Harbi")).toBeInTheDocument();
    expect(screen.queryByRole("status")).toBeNull();
    // both restored in place: A (index 0) before B (index 1), the prompt order
    const rows = [...document.querySelectorAll(".voc-row .t b")].map((b) => b.textContent);
    expect(rows).toEqual([A.term, B.term]);
    const patches = fetchMock.mock.calls.filter(([, i]) => (i as RequestInit)?.method === "PATCH").map(([, i]) => body(i as RequestInit));
    expect(patches.filter((p) => p.deleted === false)).toEqual([{ deleted: false }, { deleted: false }]);
    expect(fetchMock.mock.calls.some(([u, i]) => String(u) === "/api/vocabulary" && (i as RequestInit)?.method === "POST")).toBe(false);
  });

  it("restores a hard-deleted term by adding it back (backend without soft delete)", async () => {
    const fetchMock = stub({
      "GET /api/vocabulary": list([A]),
      "PATCH /api/vocabulary/a": (init) =>
        body(init).deleted ? new Response(null, { status: 204 }) : json({ error: "term not found" }, 404),
      "POST /api/vocabulary": () => json(term("a2", A.term, { kind: A.kind, lang: A.lang }), 201),
    });
    render(<VocabularyCard />);
    expect(await screen.findByText("Nawaf Al-Harbi")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete “Nawaf Al-Harbi”" }));
    fireEvent.click(within(screen.getByRole("status")).getByRole("button", { name: /^Undo/ }));
    await waitFor(() =>
      expect(fetchMock.mock.calls.some(([u, i]) => String(u) === "/api/vocabulary" && (i as RequestInit)?.method === "POST")).toBe(true),
    );
    expect(screen.getByText("Nawaf Al-Harbi")).toBeInTheDocument();
    const post = fetchMock.mock.calls.find(([u, i]) => String(u) === "/api/vocabulary" && (i as RequestInit)?.method === "POST");
    expect(body(post![1])).toMatchObject({ term: "Nawaf Al-Harbi", kind: "person", lang: "en", enabled: true });
  });

  it("keeps the meter equal to the server's terms-only count after add, toggle and delete", async () => {
    const D = term("d", "Qimam Platform", { kind: "product", lang: "en" });
    const fetchMock = stub({
      "GET /api/vocabulary": list([A, B]),
      "POST /api/vocabulary": () => json(D, 201),
      "PATCH /api/vocabulary/a": () => json({ ...A, enabled: false }),
      "PATCH /api/vocabulary/b": () => new Response(null, { status: 204 }),
    });
    render(<VocabularyCard />);
    await screen.findByText("Nawaf Al-Harbi");
    const meter = () => document.querySelector(".voc-bt")!.textContent;
    const server = (rows: VocabularyTerm[]) => `${promptBudget(rows).chars} / 550 characters used for the Whisper prompt`;
    expect(meter()).toBe(server([A, B]));
    fireEvent.change(screen.getByLabelText("New term"), { target: { value: D.term } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText(D.term)).toBeInTheDocument();
    expect(meter()).toBe(server([A, B, D]));
    fireEvent.click(screen.getByRole("checkbox", { name: `Send “${A.term}” in the prompt` }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([, i]) => (i as RequestInit)?.method === "PATCH")).toBe(true));
    expect(meter()).toBe(server([B, D]));
    fireEvent.click(screen.getByRole("button", { name: `Delete “${B.term}”` }));
    expect(meter()).toBe(server([D]));
  });

  it("shows why import lines will be skipped, never counting them as duplicates", async () => {
    stub({ "GET /api/vocabulary": list([A]) });
    render(<VocabularyCard />);
    await screen.findByText("Nawaf Al-Harbi");
    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    fireEvent.change(screen.getByLabelText("Terms to import"), {
      target: { value: "NEOM, place, en\nBad kind, robot, en\nNEOM" },
    });
    const reasons = screen.getByRole("list", { name: "Lines that will be skipped" });
    expect(reasons).toHaveTextContent("Bad kind");
    expect(within(reasons).getByText(/kind must be one of term, person, org, product, place/)).toBeInTheDocument();
    expect(screen.getByText("1 new · 1 duplicate skipped · 1 line rejected")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import 1 term" })).toBeEnabled();
  });

  it("imports a pasted list, previews the duplicates and reports the result", async () => {
    const pasted = [
      "نواف الحربي, person, ar",
      "Qimam Platform, product, en",
      "Tanfeeth Program",
      "Maram Al-Otaibi, person, en",
      "الهيئة السعودية للبيانات",
      "NEOM, place, en",
      "Absher, product, en",
      "تصاريح البناء",
      "Qimam Platform",
      "Absher",
    ].join("\n");
    const added = [
      term("i1", "نواف الحربي", { kind: "person", lang: "ar" }),
      term("i2", "Qimam Platform", { kind: "product", lang: "en" }),
    ];
    const fetchMock = stub({
      "GET /api/vocabulary": list([A, B]),
      "POST /api/vocabulary/import": () =>
        json({
          added: 8,
          skipped: [{ term: "Qimam Platform", why: "duplicate" }, { term: "Absher", why: "duplicate" }],
          skipped_count: 2,
          terms: added,
        }),
    });
    render(<VocabularyCard />);
    await screen.findByText("Nawaf Al-Harbi");
    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    const area = screen.getByLabelText("Terms to import");
    expect(area).toHaveAttribute("dir", "ltr");
    expect(screen.getByText("Import terms")).toBeInTheDocument();
    expect(screen.getByText(/One per line/)).toHaveTextContent("One per line — term or term,kind,lang");
    fireEvent.change(area, { target: { value: pasted } });
    expect(screen.getByText("8 new · 2 duplicates skipped")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Import 8 terms" }));
    await waitFor(() => expect(screen.queryByLabelText("Terms to import")).toBeNull());
    expect(screen.getByText("8 new · 2 duplicates skipped")).toBeInTheDocument();
    const call = fetchMock.mock.calls.find(([u]) => String(u) === "/api/vocabulary/import");
    expect(body(call![1])).toEqual({ text: pasted });
    expect(screen.getByText("Qimam Platform")).toBeInTheDocument();
  });

  it("offers .txt and .json export links in the Export menu", async () => {
    stub({ "GET /api/vocabulary": list([A, B]) });
    render(<VocabularyCard />);
    await screen.findByText("Nawaf Al-Harbi");
    const btn = screen.getByRole("button", { name: /^Export/ });
    expect(btn).toHaveAttribute("aria-haspopup", "menu");
    expect(btn).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(btn);
    expect(btn).toHaveAttribute("aria-expanded", "true");
    const menu = screen.getByRole("menu", { name: "Export vocabulary" });
    const txt = within(menu).getByRole("menuitem", { name: /^Export as \.txt/ });
    const j = within(menu).getByRole("menuitem", { name: /^Export as \.json/ });
    expect(txt).toHaveAttribute("href", "/api/vocabulary/export?format=txt");
    expect(txt).toHaveAttribute("download", "vocabulary.txt");
    expect(txt).toHaveTextContent("2 terms");
    expect(j).toHaveAttribute("href", "/api/vocabulary/export?format=json");
    expect(j).toHaveTextContent("all fields");
    fireEvent.click(txt);
    expect(screen.queryByRole("menu")).toBeNull();
  });
});

describe("prompt budget (550 characters)", () => {
  it("fits exactly 550 including the prompt label", () => {
    const b = promptBudget([term("a", "x".repeat(533))]);
    expect(b.chars).toBe(550);
    expect(b.omitted.size).toBe(0);
  });

  it("drops the first term that does not fit and every term after it", () => {
    const b = promptBudget([term("a", "x".repeat(533)), term("b", "yy"), term("c", "z")]);
    expect(b.chars).toBe(550);
    expect([...b.omitted]).toEqual(["b", "c"]);
  });

  it("skips disabled terms entirely", () => {
    const b = promptBudget([term("a", "x".repeat(600), { enabled: false }), term("b", "short")]);
    expect(b.chars).toBe(22);
    expect(b.omitted.size).toBe(0);
  });

  it("counts the term block only — the owner's own prompt is never part of it", () => {
    // prefix (17) + "Hala" (4): a long user prompt cannot push terms out of the budget
    expect(promptBudget([term("a", "Hala")]).chars).toBe(VOCAB_PREFIX.length + 4);
    expect(promptBudget([term("a", "Hala")], 550, false)).toEqual({ chars: 0, omitted: new Set() });
  });

  it("validates import lines and keeps each reason apart from the duplicates", () => {
    const plan = planImport(
      [
        "NEOM, place, en",
        "Bad kind, robot, en",
        "Bad lang, person, fr",
        "x".repeat(81),
        "NEOM",
      ].join("\n"),
      [],
    );
    expect(plan.rows).toEqual([{ term: "NEOM", kind: "place", lang: "en" }]);
    expect(plan.duplicates).toBe(1);
    expect(plan.invalid).toEqual([
      { term: "Bad kind", why: "kind must be one of term, person, org, product, place" },
      { term: "Bad lang", why: "lang must be one of ar, en" },
      { term: "x".repeat(80), why: "term must be at most 80 characters" },
    ]);
    expect(plan.skipped).toBe(4);
  });

  it("caps a paste at 500 terms, with the reason on the rest", () => {
    const text = Array.from({ length: MAX_IMPORT_TERMS + 2 }, (_, i) => `Term ${i}`).join("\n");
    const plan = planImport(text, []);
    expect(plan.rows).toHaveLength(MAX_IMPORT_TERMS);
    expect(plan.invalid).toHaveLength(2);
    expect(plan.invalid[0].why).toBe(`only ${MAX_IMPORT_TERMS} terms can be imported at once`);
  });

  it("ignores duplicate terms in an import, case-insensitively", () => {
    const plan = planImport("Absher\nabsher\n\nNEOM, place, en", [term("x", "NEOM")]);
    expect(plan.rows).toEqual([{ term: "Absher", kind: null, lang: null }]);
    expect(plan.skipped).toBe(2);
  });

  it("reads the backend's `omitted` count together with `not_sent_ids`", () => {
    const long1 = term("l1", "A".repeat(280));
    const long2 = term("l2", "B".repeat(280));
    const v = normalizeVocabulary({ terms: [long1, long2], chars_used: 296, budget: 550, omitted: 1, not_sent_ids: ["l2"], on: true });
    expect(v.omitted).toEqual(["l2"]);
    expect(v.chars_used).toBe(296);
    expect(v.budget).toBe(550);
    expect(v.on).toBe(true);
  });

  it("treats a missing `on` as on, and forces 0 / no omissions when it is off", () => {
    expect(normalizeVocabulary({ terms: [A] }).on).toBe(true);
    const off = normalizeVocabulary({ terms: [A, B], chars_used: 40, budget: 550, omitted: 1, not_sent_ids: ["b"], on: false });
    expect(off).toMatchObject({ on: false, chars_used: 0, omitted: [] });
  });

  it("counts skipped import lines from either shape", () => {
    expect(skippedCount({ skipped: 2 })).toBe(2);
    expect(skippedCount({ skipped: [{ term: "x" }, { term: "y" }], skipped_count: 2 })).toBe(2);
    expect(skippedCount({})).toBe(0);
  });
});

describe("Dictionary tab (change 33, split out by change 51)", () => {
  it("counts saved terms on the Dictionary chip and opens from ?tab=dictionary", async () => {
    stub({ "GET /api/vocabulary": list([A, B]) });
    window.history.replaceState(null, "", "#/system?tab=dictionary");
    render(<SystemPage />);
    const tab = await screen.findByRole("tab", { name: "Dictionary, 2" });
    expect(tab).toHaveAttribute("aria-selected", "true");
    expect(within(tab).getByText("2")).toHaveClass("stcnt");
    expect(screen.getByRole("tabpanel")).toHaveAttribute("id", "stpanel-dictionary");
    // the whole card moved here, including change 40's suggestions panel
    const panelEl = document.getElementById("stpanel-dictionary")!;
    expect(within(panelEl).getByRole("heading", { name: "Dictionary" })).toBeInTheDocument();
    expect(await within(panelEl).findByRole("region", { name: /Suggested from your edits/ })).toBeInTheDocument();
    // …and Wording is not the visible panel, so its cards are not exposed
    expect(screen.queryByRole("heading", { name: "Text model" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Clean up" })).toBeNull();
    expect(window.location.hash).toBe("#/system?tab=dictionary");
  });

  it("keeps ?tab=text on Text & documents (text model + clean up) with no Dictionary chip", async () => {
    stub({ "GET /api/vocabulary": list([A, B]) });
    window.history.replaceState(null, "", "#/system?tab=text");
    render(<SystemPage />);
    // the count moved with the card: Wording carries no chip even though two terms exist
    const wtab = await screen.findByRole("tab", { name: "Text & documents" });
    expect(wtab).toHaveAttribute("aria-selected", "true");
    expect(wtab.querySelector(".stcnt")).toBeNull();
    expect(screen.getByRole("tabpanel")).toHaveAttribute("id", "stpanel-text");
    // the Wording panel is Text model + Clean up side by side — the grid's own children, no wrapper
    const wpanel = document.getElementById("stpanel-text")!;
    expect(within(wpanel).getByRole("heading", { name: "Text model" })).toBeInTheDocument();
    expect(within(wpanel).getByRole("heading", { name: "Clean up" })).toBeInTheDocument();
    expect(wpanel.querySelector("#h-voc")).toBeNull();
    expect(wpanel.querySelector(".voc")).toBeNull();
    expect(wpanel.querySelector(".voc-side")).toBeNull();
    // #56m: Text & documents — the Wording section grid holds exactly the two cards
    expect(wpanel.querySelector(".stsec")!.children).toHaveLength(2);
    // B4: the Wording "Clean up" card is informational — no hardcoded "Ready" status
    const clean = screen.getByRole("heading", { name: "Clean up" }).closest("section")!;
    expect(clean.querySelector(".pill")).toBeNull();
    // 52c: the card points at the Clean up tab, which is where the transcript is cleaned now
    expect(clean).toHaveTextContent("Clean up tab");
    // changes 37/38: both cards are real now; no "Next stage" placeholder remains.
    expect(screen.getByRole("group", { name: "Text model source" })).toBeInTheDocument();
    expect(screen.queryByText("Next stage")).not.toBeInTheDocument();
    expect(window.location.hash).toBe("#/system?tab=text");
  });

  it("hides the chip when there are no terms", async () => {
    stub();
    window.history.replaceState(null, "", "#/system?tab=dictionary");
    render(<SystemPage />);
    expect(await screen.findByRole("tabpanel")).toHaveAttribute("id", "stpanel-dictionary");
    const tab = screen.getByRole("tab", { selected: true });
    expect(tab).toHaveTextContent("Dictionary");
    expect(tab.querySelector(".stcnt")).toBeNull();
    expect(window.location.hash).toBe("#/system?tab=dictionary");
  });

  // Source guard only: it proves the class/token pair that shipped, not the rendered contrast.
  // The browser pass at 2560×1440 and 390×844, light and dark, is still required and is owed
  // (evidence folder: design/whisper-ui/review-out/p38-vocabulary/).
  it("source guard (#33b): the count chip uses --on-primary, not an 80% mix", () => {
    const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
    expect(css).toMatch(/\.sttabs \[role=tab\]\[aria-selected=true\] \.stcnt \{ color: var\(--on-primary\); \}/);
    expect(css).not.toContain("color-mix(in srgb, var(--on-primary) 80%");
  });
});

describe("#69 live updates", () => {
  it("a vocabulary change re-reads the list (no Loading flash) and the Dictionary tab count follows from another tab", async () => {
    let terms = [A, B];
    stub({ "GET /api/vocabulary": () => list(terms)() });
    window.history.replaceState(null, "", "#/system");
    render(<SystemPage />);
    // The Dictionary panel is hidden (Machines & models is open) — its count still follows.
    expect(await screen.findByRole("tab", { name: "Dictionary, 2" })).toHaveAttribute("aria-selected", "false");
    terms = [A, B, C];
    emitChange("vocabulary");
    expect(await screen.findByRole("tab", { name: "Dictionary, 3" })).toBeInTheDocument();
  });

  it("a term added elsewhere shows in the open card", async () => {
    let terms = [A];
    stub({ "GET /api/vocabulary": () => list(terms)() });
    render(<VocabularyCard />);
    await screen.findByText("Nawaf Al-Harbi");
    terms = [A, C];
    emitChange("vocabulary");
    expect(await screen.findByText("Hala")).toBeInTheDocument();
    expect(screen.queryByText(/Loading/)).toBeNull();
  });
});

describe("#69 review W1", () => {
  it("an event during an add is read once the add settles (no second event)", async () => {
    let terms: VocabularyTerm[] = [];
    let release!: () => void;
    const f = stub({
      "GET /api/vocabulary": () => list(terms)(),
      "POST /api/vocabulary": () => new Promise<Response>((r) => (release = () => r(json(term("new", "Qimam Platform"), 201)))),
    });
    render(<VocabularyCard />);
    await screen.findByText("No terms yet");
    fireEvent.change(screen.getByLabelText("New term"), { target: { value: "Qimam Platform" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    const gets = () => f.mock.calls.filter(([u, i]) => String(u) === "/api/vocabulary" && !(i as RequestInit)?.method).length;
    const n = gets();
    terms = [term("new", "Qimam Platform"), C]; // another tab added Hala meanwhile
    emitChange("vocabulary");
    await new Promise((r) => setTimeout(r, 700));
    expect(gets()).toBe(n);
    release();
    expect(await screen.findByText("Hala")).toBeInTheDocument();
    expect(gets()).toBe(n + 1);
  });
});
