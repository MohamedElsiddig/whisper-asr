/**
 * P3.8 · S6 (change 40): **Suggested from your edits**, inside the Vocabulary card.
 *
 * Design: `design/whisper-ui/mockups/p38-editing.md` §3 — panel only (no dot outside the Wording tab),
 * evidence `3 edits`, cap 20, nothing added automatically.
 */
import { emitChange } from "./changeFeed";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests, jobEventListeners } from "../api/store";
import type { VocabCandidate, VocabularyTerm } from "../api/types";
import { VocabularyCard } from "../components/Vocabulary";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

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

const body = (init?: RequestInit) => JSON.parse(String(init?.body));

const term = (id: string, name: string): VocabularyTerm => ({ id, term: name, kind: null, lang: null, enabled: true });

const VOCAB = () => json({ terms: [term("t1", "SABIC")], chars_used: 22, budget: 550, omitted: 0, not_sent_ids: [], on: true });

const cand = (id: string, name: string, o: Partial<VocabCandidate> = {}): VocabCandidate => ({
  id,
  term: name,
  from: "nawaf al harbi",
  job_id: "j1",
  filename: "recording-2.m4a",
  t: 768,
  edits: 3,
  score: 0.8,
  context: "the request from Nawaf Al-Harbi about the budget",
  created_at: "2026-10-23T10:00:00Z",
  ...o,
});

const CANDIDATES = (...items: VocabCandidate[]) => json({ items, count: items.length });

beforeEach(() => {
  localStorage.clear();
  window.history.replaceState(null, "", "#/");
});

afterEach(() => {
  vi.unstubAllGlobals();
  act(() => setStateForTests({ workers: null, host: null, hostStatus: "loading" }));
});

const panel = () => screen.getByRole("region", { name: /Suggested from your edits/ });

describe("change 40: suggested from your edits", () => {
  it("says Nothing yet when there is no candidate", async () => {
    stub({ "GET /api/vocabulary": VOCAB, "GET /api/vocabulary/candidates": () => CANDIDATES() });
    render(<VocabularyCard />);
    expect(await screen.findByText("Nothing yet.")).toBeInTheDocument();
    expect(screen.getByText("Correct a line in a transcript and the fix shows up here.")).toBeInTheDocument();
    expect(within(panel()).queryByText("Add all")).toBeNull();
  });

  it("draws a row with the term, what Whisper wrote, the context, the recording link and the evidence", async () => {
    stub({ "GET /api/vocabulary": VOCAB, "GET /api/vocabulary/candidates": () => CANDIDATES(cand("c1", "Nawaf Al-Harbi")) });
    render(<VocabularyCard />);
    const row = (await screen.findByText("Nawaf Al-Harbi", { selector: "b" })).closest("li")!;
    // <bdi> isolates the quoted value, so match the row's text (the quotes stay on the right side)
    expect(row.textContent).toContain("from “nawaf al harbi”");
    expect(row.textContent).toContain("the request from Nawaf Al-Harbi about the budget");
    expect(within(row).getByRole("link", { name: /recording-2\.m4a · 12:48/ })).toHaveAttribute("href", "#/job/j1?t=768");
    expect(within(row).getByText(/3 edits/)).toBeInTheDocument();
    expect(within(panel()).getByText("1")).toBeInTheDocument(); // the count chip
    expect(within(panel()).getByRole("button", { name: "Add all" })).toBeInTheDocument();
  });

  it("Add puts the term in the list and offers Added “…” + Undo", async () => {
    const f = stub({
      "GET /api/vocabulary": VOCAB,
      "GET /api/vocabulary/candidates": () => CANDIDATES(cand("c1", "Nawaf Al-Harbi")),
      "POST /api/vocabulary/candidates/c1/accept": () => json({ term: term("t2", "Nawaf Al-Harbi") }),
    });
    render(<VocabularyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add “Nawaf Al-Harbi”" }));

    expect(await screen.findByText("Added “Nawaf Al-Harbi”")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Add “Nawaf Al-Harbi”" })).toBeNull());
    const list = screen.getByRole("list", { name: "Vocabulary terms" });
    expect(within(list).getByText("Nawaf Al-Harbi")).toBeInTheDocument();
    expect(f.mock.calls.some(([u, i]) => String(u) === "/api/vocabulary/candidates/c1/accept" && i?.method === "POST")).toBe(true);
    expect(screen.getByRole("button", { name: /Undo/ })).toBeInTheDocument();
  });

  it("keeps the row and offers Retry when Add fails", async () => {
    stub({
      "GET /api/vocabulary": VOCAB,
      "GET /api/vocabulary/candidates": () => CANDIDATES(cand("c1", "Hala Nasser", { from: "hala nasser", edits: 2 })),
      "POST /api/vocabulary/candidates/c1/accept": () => json({ error: "boom" }, 500),
    });
    render(<VocabularyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add “Hala Nasser”" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't add “Hala Nasser”. Try again.");
    expect(screen.getByRole("button", { name: "Retry adding “Hala Nasser”" })).toBeInTheDocument();
    expect(document.querySelector(".sug-row")!.textContent).toContain("from “hala nasser”");
  });

  it("says Already in your vocabulary for a term the list already holds, with only Dismiss", async () => {
    stub({ "GET /api/vocabulary": VOCAB, "GET /api/vocabulary/candidates": () => CANDIDATES(cand("c1", "sabic")) });
    render(<VocabularyCard />);
    expect(await screen.findByText("Already in your vocabulary")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add “sabic”" })).toBeNull();
    expect(screen.getByRole("button", { name: "Dismiss “sabic”" })).toBeInTheDocument();
  });

  it("turns a 409 from accept into the duplicate state", async () => {
    stub({
      "GET /api/vocabulary": VOCAB,
      "GET /api/vocabulary/candidates": () => CANDIDATES(cand("c1", "Maha Al-Otaibi")),
      "POST /api/vocabulary/candidates/c1/accept": () => json({ error: "already in the vocabulary" }, 409),
    });
    render(<VocabularyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add “Maha Al-Otaibi”" }));
    expect(await screen.findByText("Already in your vocabulary")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add “Maha Al-Otaibi”" })).toBeNull();
  });

  it("Add all adds every row in one request and says Added N terms", async () => {
    const f = stub({
      "GET /api/vocabulary": VOCAB,
      "GET /api/vocabulary/candidates": () =>
        CANDIDATES(cand("c1", "Nawaf Al-Harbi"), cand("c2", "SABIC", { created_at: "2026-10-23T09:00:00Z" }), cand("c3", "مها العتيبي", { created_at: "2026-10-23T08:00:00Z" })),
      "POST /api/vocabulary/candidates/accept-all": () =>
        json({ added: 3, terms: [term("t2", "Nawaf Al-Harbi"), term("t3", "SABIC"), term("t4", "مها العتيبي")] }),
    });
    render(<VocabularyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add all 3" }));

    expect(await screen.findByText("Added 3 terms")).toBeInTheDocument();
    const sent = f.mock.calls.find(([u]) => String(u) === "/api/vocabulary/candidates/accept-all")!;
    expect(body(sent[1])).toEqual({ ids: ["c1", "c2", "c3"] });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Add all 3" })).toBeNull());
    expect(screen.getByText("Nothing yet.")).toBeInTheDocument();
  });

  it("after the last Dismiss: All caught up, the dismissed count, and Undo", async () => {
    stub({
      "GET /api/vocabulary": VOCAB,
      "GET /api/vocabulary/candidates": () => CANDIDATES(cand("c1", "Nawaf Al-Harbi")),
      "POST /api/vocabulary/candidates/c1/dismiss": () => new Response(null, { status: 204 }),
    });
    render(<VocabularyCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Dismiss “Nawaf Al-Harbi”" }));

    expect(await screen.findByText("All caught up.")).toBeInTheDocument();
    expect(screen.getByText(/You dismissed 1 suggestion\./)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(screen.getByRole("button", { name: "Add “Nawaf Al-Harbi”" })).toBeInTheDocument();
  });

  it("keeps the newest 20 and says the older ones are dropped", async () => {
    const many = Array.from({ length: 25 }, (_, i) =>
      cand(`c${i}`, `Name ${i}`, { created_at: new Date(Date.UTC(2026, 9, 23, 12, 0, 0) - i * 60000).toISOString() }),
    );
    stub({ "GET /api/vocabulary": VOCAB, "GET /api/vocabulary/candidates": () => CANDIDATES(...many) });
    render(<VocabularyCard />);
    const list = await screen.findByRole("list", { name: "Suggested terms" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(20);
    expect(within(list).getByText("Name 0")).toBeInTheDocument();
    expect(within(list).queryByText("Name 20")).toBeNull();
    expect(within(panel()).getByText("20")).toBeInTheDocument();
    expect(screen.getByText("Only the newest 20 are kept — older suggestions are dropped.")).toBeInTheDocument();
    expect(within(panel()).getByRole("button", { name: "Add all 20" })).toBeInTheDocument();
  });

  it("draws no panel when the candidates endpoint is missing (the card itself still works)", async () => {
    stub({
      "GET /api/vocabulary": VOCAB,
      "GET /api/vocabulary/candidates": () => json({ error: "not found" }, 404),
    });
    render(<VocabularyCard />);
    expect(await screen.findByRole("list", { name: "Vocabulary terms" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: /Suggested from your edits/ })).toBeNull();
  });

  it("re-reads the suggestions when the tab becomes visible and on a job/segments event", async () => {
    // A suggestion is created by a saved line edit, which this tab learns about as an SSE event (or not
    // at all while it slept): the panel must not stay on its first answer (review finding 3).
    let answer: VocabCandidate[] = [];
    const f = stub({
      "GET /api/vocabulary": VOCAB,
      "GET /api/vocabulary/candidates": () => CANDIDATES(...answer),
    });
    render(<VocabularyCard />);
    expect(await screen.findByText("Nothing yet.")).toBeInTheDocument();
    const gets = () => f.mock.calls.filter(([u]) => String(u) === "/api/vocabulary/candidates").length;
    expect(gets()).toBe(1);

    // the edit lands elsewhere; the tab is brought back to the front
    answer = [cand("c1", "Nawaf Al-Harbi")];
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(await screen.findByRole("button", { name: "Add “Nawaf Al-Harbi”" }, { timeout: 4000 })).toBeInTheDocument();
    expect(gets()).toBe(2);

    // and an SSE `segments`/`job` event does the same
    answer = [cand("c1", "Nawaf Al-Harbi"), cand("c2", "Hala Nasser", { from: "hala nasser", created_at: "2026-10-23T09:00:00Z" })];
    act(() => {
      jobEventListeners.forEach((fn) => fn("segments", "j1"));
    });
    expect(await screen.findByRole("button", { name: "Add “Hala Nasser”" }, { timeout: 4000 })).toBeInTheDocument();
    expect(gets()).toBe(3);
  }, 15000);
});

describe("#69 live updates", () => {
  it("a vocabulary change re-reads the suggestions (learned or dismissed elsewhere)", async () => {
    let items: VocabCandidate[] = [];
    stub({ "GET /api/vocabulary": VOCAB, "GET /api/vocabulary/candidates": () => CANDIDATES(...items) });
    render(<VocabularyCard />);
    await screen.findByText(/Nothing yet/);
    items = [cand("c1", "Nawaf Al-Harbi")];
    emitChange("vocabulary");
    expect(await within(await screen.findByRole("region", { name: /Suggested from your edits/ })).findByText("Nawaf Al-Harbi")).toBeInTheDocument();
  });
});
