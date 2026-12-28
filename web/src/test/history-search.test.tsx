import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { CHANGE_DEBOUNCE_MS } from "../api/changes";
import { emitChange } from "./changeFeed";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { IndexStatus, Job, SearchHit } from "../api/types";
import { HistoryPage } from "../pages/History";
import { estimateEta, INDEX_POLL_MS, INDEX_SLOW_POLL_MS, normaliseIndexStatus, progressPct } from "../lib/localIndex";
import { MEANING_KEY, isMixed, meaningCount, meaningNote } from "../lib/search";
import { historyHref, parseHistoryFilters } from "../lib/history";

/**
 * Change 52b (approved 2026-10-27): **the Search page folded into History.** These are #35a/#41a–d's tests,
 * retargeted at the one card that now owns them: the same debounce, snippet anatomy, meaning switch and local
 * index — plus the recordings table they sit in.
 */

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");

/** Sample data only — never a real recording (the repo carries no meeting content). */
const hit = (o: Partial<SearchHit> = {}): SearchHit => ({
  job_id: "j1",
  filename: "Weekly sync.m4a",
  created_at: new Date(2026, 9, 26, 14, 2).toISOString(),
  language: "en",
  model: "whisper-large-v3",
  audio_sec: 1574,
  start: 812.4,
  speaker: null,
  snippet: "The <mark>budget</mark> for Q4 is approved, so we can start hiring next month.",
  score: -1,
  matched: 1,
  ...o,
});

const job = (o: Partial<Job> = {}): Job => ({
  id: "j1",
  filename: "Weekly sync.m4a",
  source: "upload",
  size_bytes: 1,
  audio_sec: 1574,
  language_req: "auto",
  language: "en",
  language_source: "detected",
  prompt: "",
  status: "done",
  progress: 1,
  eta_sec: null,
  queue_position: null,
  error: null,
  created_at: new Date(2026, 9, 26, 14, 2).toISOString(),
  started_at: null,
  finished_at: null,
  processing_sec: 100,
  speed_x: 15.5,
  segment_count: 3,
  audio_available: true,
  documents: { status: "none", error: null, files: [] },
  model: "whisper-large-v3",
  ...o,
});

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>;

/** `/api/jobs` answers the table; every other URL goes to the test's own handler. */
function stub(handler: Handler = () => json({ hits: [], total: 0, recordings: 0, next_cursor: null }), jobs: Job[] = []) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.startsWith("/api/jobs")) return json({ items: jobs, next_cursor: null });
    // P4 78-14: History reads the people for its "Who spoke" filter while searching.
    if (url === "/api/people") return json([]);
    return handler(url, init);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

const body = (init?: RequestInit) => JSON.parse(String(init?.body));
const searchCalls = (m: ReturnType<typeof stub>) => m.mock.calls.filter((c) => String(c[0]) === "/api/search");
const searchInput = () => screen.getByLabelText("Search file names and what was said");
const modeSwitch = () => screen.getByRole("switch", { name: "Search by meaning" });
const snippetLinksOf = () => screen.queryAllByRole("link", { name: /^Open Weekly sync\.m4a at / });
/** `n` hits for one recording, all claiming `matched` matches in that recording. */
const many = (n: number, matched = n, start0 = 60) => Array.from({ length: n }, (_, i) => hit({ start: start0 + i * 60, idx: i, matched }));

beforeEach(() => {
  localStorage.clear();
  window.history.replaceState(null, "", "#/history");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("the field searches recordings and what was said (52b)", () => {
  it("an empty field is the recordings table — no search request, no count line", async () => {
    const fetchMock = stub(undefined, [job()]);
    render(<HistoryPage />);
    await screen.findByText("Weekly sync.m4a");
    expect(searchCalls(fetchMock)).toHaveLength(0);
    expect(document.querySelector(".smeta")).toBeNull();
    expect(screen.getByText("All recordings")).toBeInTheDocument();
  });

  it("debounces, shows the skeleton, then three snippet links under the matching recording", async () => {
    let release: (r: Response) => void = () => {};
    const fetchMock = stub((_url, init) => {
      if (body(init).cursor) return json({ hits: [hit({ job_id: "j2", filename: "Other.m4a", start: 5 })], total: 48, recordings: 4, next_cursor: null });
      return new Promise<Response>((res) => { release = res; });
    });
    const { container } = render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });

    await waitFor(() => expect(searchCalls(fetchMock)).toHaveLength(1));
    expect(body(searchCalls(fetchMock)[0][1])).toMatchObject({ q: "budget", limit: 20 });
    expect(screen.getByText("Searching…")).toBeInTheDocument();
    expect(container.querySelectorAll(".skg")).toHaveLength(3);

    await act(async () => {
      release(json({ hits: many(3, 12), total: 48, recordings: 4, next_cursor: "c2" }));
    });

    expect(screen.getByText("Weekly sync.m4a")).toBeInTheDocument();
    expect(screen.getByText("12 matches")).toBeInTheDocument();
    expect(container.querySelector(".smeta")).toHaveTextContent("4 recordings · 48 matches for “budget”");
    const snippetLinks = snippetLinksOf();
    expect(snippetLinks).toHaveLength(3);
    expect(snippetLinks[0]).toHaveAttribute("href", "#/job/j1?t=60");
    expect(snippetLinks[0]).toHaveAccessibleName(/Open Weekly sync\.m4a at 01:00: The budget for Q4/);
    expect(container.querySelectorAll(".stxt mark").length).toBeGreaterThan(0);

    // footer pagination: "Show more matches" appends a second recording
    fireEvent.click(screen.getByRole("button", { name: "Show more matches" }));
    await waitFor(() => expect(searchCalls(fetchMock)).toHaveLength(2));
    expect(body(searchCalls(fetchMock)[1][1])).toMatchObject({ q: "budget", cursor: "c2" });
    expect(await screen.findByText("Other.m4a")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show more matches" })).toBeNull();
  });

  it("drops a page-2 answer that belongs to a query the user already replaced", async () => {
    let releaseOld: (r: Response) => void = () => {};
    const fetchMock = stub((_url, init) => {
      const b = body(init);
      if (b.cursor) return new Promise<Response>((res) => { releaseOld = res; });
      if (b.q === "old") return json({ hits: [hit({ job_id: "old", filename: "Old.m4a", start: 1 })], total: 40, recordings: 2, next_cursor: "c2" });
      return json({ hits: [hit({ job_id: "new", filename: "New.m4a", start: 2 })], total: 1, recordings: 1, next_cursor: null });
    });
    render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "old" } });
    await screen.findByText("Old.m4a");
    fireEvent.click(screen.getByRole("button", { name: "Show more matches" }));
    await waitFor(() => expect(searchCalls(fetchMock)).toHaveLength(2));

    // the user retypes before page 2 lands
    fireEvent.change(searchInput(), { target: { value: "new" } });
    await screen.findByText("New.m4a");

    await act(async () => {
      releaseOld(json({ hits: [hit({ job_id: "stale", filename: "Stale.m4a", start: 3 })], total: 40, recordings: 2, next_cursor: "c9" }));
    });
    expect(screen.queryByText("Stale.m4a")).toBeNull();
    expect(screen.queryByRole("button", { name: "Show more matches" })).toBeNull();
    expect(screen.getByText("New.m4a")).toBeInTheDocument();
  });

  it("shows the rows skeleton on the first load, not a bare `Loading…` row (52 · D6)", async () => {
    let release: (r: Response) => void = () => {};
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith("/api/jobs")) return new Promise<Response>((res) => { release = res; });
      return Promise.resolve(json({}));
    });
    vi.stubGlobal("fetch", fetchMock);
    const { container } = render(<HistoryPage />);
    expect(container.querySelectorAll(".skg")).toHaveLength(3);
    expect(container.querySelector("table.dt tbody")!.textContent).not.toContain("Loading…");
    await act(async () => {
      release(json({ items: [job()], next_cursor: null }));
    });
    await screen.findByText("Weekly sync.m4a");
    expect(container.querySelectorAll(".skg")).toHaveLength(0);
  });

  it("keeps a recording whose file name matched even when no spoken line did", async () => {
    // `/api/jobs?q=budget` finds the name; the words find nothing.
    stub(() => json({ hits: [], total: 0, recordings: 0, next_cursor: null }), [job({ filename: "budget-meeting.m4a" })]);
    const { container } = render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await waitFor(() => expect(container.querySelector(".smeta")).toHaveTextContent("for “budget”"));
    expect(await screen.findByText("budget-meeting.m4a")).toBeInTheDocument();
    expect(container.querySelector("tr.sn")).toBeNull();
    // W1: the union is reported — one name match and no spoken line is "1 recording · 0 matches",
    // never "0 recordings" above a listed row; the footer and the count line agree.
    expect(container.querySelector(".smeta")).toHaveTextContent("1 recording · 0 matches for “budget”");
    expect(container.querySelector(".tfoot")).toHaveTextContent("Showing 1 recording");
  });

  it("sends the language, range and filtered switch, and says so in the count line", async () => {
    const fetchMock = stub(() => json({ hits: [hit()], total: 1, recordings: 1, next_cursor: null }));
    const { container } = render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await waitFor(() => expect(searchCalls(fetchMock)).toHaveLength(1));

    // 52b: one date vocabulary, default Any time
    expect(screen.getByLabelText("Date range")).toHaveValue("any");
    fireEvent.click(screen.getByRole("button", { name: "Arabic" }));
    await waitFor(() => expect(searchCalls(fetchMock)).toHaveLength(2));
    expect(body(searchCalls(fetchMock)[1][1])).toMatchObject({ language: "ar" });

    fireEvent.change(screen.getByLabelText("Date range"), { target: { value: "30d" } });
    await waitFor(() => expect(searchCalls(fetchMock)).toHaveLength(3));
    expect(body(searchCalls(fetchMock)[2][1]).since).toBeTruthy();

    fireEvent.click(screen.getByLabelText("Include filtered lines"));
    await waitFor(() => expect(searchCalls(fetchMock)).toHaveLength(4));
    expect(body(searchCalls(fetchMock)[3][1])).toMatchObject({ include_filtered: true });
    expect(container.querySelector(".smeta")).toHaveTextContent("· includes hidden filler lines");
    expect(container.querySelector(".smeta")).toHaveTextContent("1 recording · 1 match for “budget”");
  });

  it("no results: the query is echoed, the hint follows the switch, and Clear filters resets everything", async () => {
    stub();
    render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budgetary" } });
    await screen.findByText("No matches for “budgetary”");
    expect(screen.getByText(/Try a shorter word — search matches the start of words/)).toBeInTheDocument();
    expect(screen.getByText("Lines hidden as Whisper filler are not searched — include them above.")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Include filtered lines"));
    await screen.findByText("Lines hidden as Whisper filler are not searched.");
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(searchInput()).toHaveValue("");
    await screen.findByText("No recordings yet");
  });

  it("error: one alert row with Retry that repeats the same search", async () => {
    let n = 0;
    const fetchMock = stub(() => (++n === 1 ? json({ error: "the index is being rebuilt (2 of 4 recordings)" }, 503) : json({ hits: [hit()], total: 1, recordings: 1, next_cursor: null })));
    render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't search: the index is being rebuilt (2 of 4 recordings).");
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(searchCalls(fetchMock)).toHaveLength(2));
    expect(screen.getByText("Weekly sync.m4a")).toBeInTheDocument();
  });

  it("Arabic snippets are RTL with lang=ar, timestamps stay LTR", async () => {
    stub(() => json({ hits: [hit({ snippet: "…ناقشنا الـ <mark>budget</mark> مع فريق المنتج…", language: "ar", matched: 1 })], total: 1, recordings: 1, next_cursor: null }));
    const { container } = render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await screen.findByText("1 match");
    const text = container.querySelector(".stxt")!;
    expect(text).toHaveAttribute("dir", "rtl");
    expect(text).toHaveAttribute("lang", "ar");
    expect(container.querySelector(".tchip")).toHaveTextContent("13:32");
  });

  it("keeps the query in the URL with replaceState, and Clear search empties both", async () => {
    stub();
    render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await waitFor(() => expect(window.location.hash).toBe("#/history?q=budget"));
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(searchInput()).toHaveValue("");
    await waitFor(() => expect(window.location.hash).toBe("#/history"));
    expect(screen.getByText("No recordings yet")).toBeInTheDocument();
  });

  it("opens on a deep link's query and filters (including the retired #/search link)", async () => {
    window.history.replaceState(null, "", "#/search?q=budget&lang=ar");
    const fetchMock = stub(() => json({ hits: [hit({ language: "ar" })], total: 1, recordings: 1, next_cursor: null }));
    render(<HistoryPage />);
    expect(searchInput()).toHaveValue("budget");
    expect(screen.getByRole("button", { name: "Arabic" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(searchCalls(fetchMock)).toHaveLength(1));
    expect(body(searchCalls(fetchMock)[0][1])).toMatchObject({ q: "budget", language: "ar" });
    await waitFor(() => expect(window.location.hash).toBe("#/history?q=budget&lang=ar"));
  });
});

describe("the recording rows (52b/52f1)", () => {
  it("shows Model and Source instead of Worker, and Source names a 2-channel recording a Call", async () => {
    stub(undefined, [
      job({ id: "a", filename: "call.webm", source: "record", channels: 2, model: "large-v3" }),
      job({ id: "b", filename: "memo.m4a", source: "upload", model: "whisper-large-v3-turbo" }),
    ]);
    const { container } = render(<HistoryPage />);
    await screen.findByText("call.webm");
    const heads = [...container.querySelectorAll("table.dt th")].map((th) => th.textContent);
    expect(heads).toEqual(["Date", "File", "Duration", "Language", "Model", "Source", "Speed", "Status", "Actions"]);
    const cells = [...container.querySelectorAll("table.dt tbody td")].map((td) => td.textContent);
    expect(cells).toContain("Call");
    expect(cells).toContain("large-v3"); // an old row of a retired model: the stored name
    expect(cells).toContain("Turbo");
    expect(cells).toContain("Upload");
  });

  it("filters by Source and by Model in the page (the API takes neither)", async () => {
    const fetchMock = stub(undefined, [
      job({ id: "a", filename: "call.webm", source: "record", channels: 2, model: "large-v3" }),
      job({ id: "b", filename: "memo.m4a", source: "upload", model: "whisper-large-v3-turbo" }),
    ]);
    render(<HistoryPage />);
    await screen.findByText("call.webm");
    const before = fetchMock.mock.calls.filter((c) => String(c[0]).startsWith("/api/jobs")).length;

    fireEvent.change(screen.getByLabelText("Source"), { target: { value: "call" } });
    await waitFor(() => expect(screen.queryByText("memo.m4a")).toBeNull());
    expect(screen.getByText("call.webm")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Source"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "turbo" } });
    await waitFor(() => expect(screen.queryByText("call.webm")).toBeNull());
    expect(screen.getByText("memo.m4a")).toBeInTheDocument();
    // model/source are page-side: no second recordings request for either
    expect(fetchMock.mock.calls.filter((c) => String(c[0]).startsWith("/api/jobs")).length).toBe(before);
  });

  it("the empty states use `.sempty`: no recordings yet → Transcribe; nothing matches → Clear filters", async () => {
    stub();
    const { container, unmount } = render(<HistoryPage />);
    await screen.findByText("No recordings yet");
    expect(container.querySelector(".sempty .ic")).not.toBeNull();
    expect(container.querySelector(".sempty a.btn")).toHaveAttribute("href", "#/");
    unmount();

    stub(undefined, [job({ id: "memo", filename: "memo.m4a", language: "en", status: "done" })]);
    const second = render(<HistoryPage />);
    await screen.findByText("memo.m4a");
    // Source is a page-side filter (the API takes no source), so the empty state is the page's own.
    fireEvent.change(screen.getByLabelText("Source"), { target: { value: "link" } });
    await screen.findByText("No recordings match these filters");
    expect(second.container.querySelector(".sempty button")).toHaveTextContent("Clear filters");
    fireEvent.click(second.container.querySelector(".sempty button") as HTMLElement);
    await waitFor(() => expect(screen.getByLabelText("Source")).toHaveValue(""));
  });
});

/**
 * 52 · D2: the query found recordings and a page-side filter hides them all. The empty state must blame the
 * filters (not the words), and the count line must agree with it.
 */
describe("a page-side filter that hides the query's matches (52 · D2)", () => {
  const THREE = () => [
    hit({ job_id: "j1", filename: "weekly.m4a", matched: 1 }),
    hit({ job_id: "j2", filename: "other.m4a", start: 10, idx: 2, matched: 1 }),
    hit({ job_id: "j3", filename: "third.m4a", start: 20, idx: 3, matched: 1 }),
  ];
  const threeHits = () => json({ hits: THREE(), total: 3, recordings: 3, next_cursor: null });

  async function searchThen(filter: "Source" | "Model" | "Status", value: string) {
    const view = render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "retention" } });
    await waitFor(() => expect(view.container.querySelector(".smeta")).toHaveTextContent("3 recordings · 3 matches for “retention”"));
    fireEvent.change(screen.getByLabelText(filter), { target: { value } });
    await screen.findByText("No recordings match these filters");
    // the count line says what is on screen, not the raw query total
    expect(view.container.querySelector(".smeta")).toHaveTextContent("0 of 3 recordings · 3 matches for “retention”");
    expect(screen.getByText(/3 recordings match “retention”, but the filters hide them all\./)).toBeInTheDocument();
    // Clear filters is the shipped `clear`: it drops the filters **and** the query, so the table comes back
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(searchInput()).toHaveValue(""));
    expect(view.container.querySelector(".smeta")).toBeNull();
    return view;
  }

  it("Source: the query has 3 recordings, Recording hides all 3", async () => {
    stub(threeHits, [job({ id: "j1", filename: "weekly.m4a", source: "upload" })]);
    await searchThen("Source", "record");
  });

  it("Model: the query has 3 recordings, Turbo · Arabic dialects hides the Turbo one and the search-only ones", async () => {
    stub(threeHits, [job({ id: "j1", filename: "weekly.m4a", model: "whisper-large-v3-turbo" })]);
    await searchThen("Model", "turbo-ar");
  });

  it("Status: no failed recording, so the query's matches are all hidden by Status", async () => {
    // the API applies Status to the recordings request, so its answer is empty; the search's are not.
    stub(threeHits, []);
    await searchThen("Status", "failed");
  });

  it("keeps the query-only message when the query itself found nothing", async () => {
    stub(() => json({ hits: [], total: 0, recordings: 0, next_cursor: null }), []);
    const { container } = render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "zzzz" } });
    await screen.findByText("No matches for “zzzz”");
    expect(screen.queryByText("No recordings match these filters")).toBeNull();
    expect(container.querySelector(".smeta")).toHaveTextContent("0 recordings · 0 matches for “zzzz”");
  });
});

describe("Show N more in this recording (S3 follow-up)", () => {
  it("asks for the whole recording, appends the new hits once, then drops the control", async () => {
    let expanded = false;
    const fetchMock = stub((_url, init) => {
      const b = body(init);
      if (b.job_id) {
        expanded = true;
        return json({ hits: many(5, 12), total: 12, recordings: 1, next_cursor: null });
      }
      return json({ hits: many(3, 12), total: 12, recordings: 1, next_cursor: null });
    });
    render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    const more = await screen.findByRole("button", { name: /Show 9 more in this recording/ });
    fireEvent.click(more);
    await waitFor(() => expect(expanded).toBe(true));
    expect(await screen.findByText(/Show 7 more in this recording/)).toBeInTheDocument();
    expect(body(searchCalls(fetchMock)[1][1])).toMatchObject({ q: "budget", job_id: "j1", per_recording: 50 });
  });

  it("shows a loading state on the expander", async () => {
    let release: (r: Response) => void = () => {};
    stub((_url, init) => {
      if (body(init).job_id) return new Promise<Response>((res) => { release = res; });
      return json({ hits: many(3, 12), total: 12, recordings: 1, next_cursor: null });
    });
    render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    const more = await screen.findByRole("button", { name: /Show 9 more in this recording/ });
    fireEvent.click(more);
    expect(await screen.findByRole("button", { name: "Loading…" })).toBeDisabled();
    await act(async () => {
      release(json({ hits: many(5, 12), total: 12, recordings: 1, next_cursor: null }));
    });
    await screen.findByRole("button", { name: /Show 7 more in this recording/ });
  });

  it("says how many matches the per-recording cap leaves out", async () => {
    stub(() => json({ hits: many(50, 60), total: 60, recordings: 1, next_cursor: null }));
    render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    expect(await screen.findByText("+10 not shown")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Show \d+ more/ })).toBeNull();
  });

  it("Show N more does not flip the badges: mixed is decided from the initial page (52 · D5)", async () => {
    stub((_url, init) => {
      if (body(init).job_id) {
        return json({ hits: [...many(2, 5), meaningHit({ start: 900, idx: 11 })], total: 5, recordings: 1, next_cursor: null });
      }
      return json({ hits: many(2, 5), total: 5, recordings: 1, next_cursor: null });
    });
    const { container } = render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await waitFor(() => expect(container.querySelectorAll(".snip")).toHaveLength(2));
    // one kind on the first page → no badge on any row
    expect(container.querySelectorAll(".mk")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: /Show 3 more in this recording/ }));
    await waitFor(() => expect(container.querySelectorAll(".snip")).toHaveLength(3));
    // the expanded line is a meaning hit, but the badges stay off: they follow the initial page only
    expect(container.querySelectorAll(".mk")).toHaveLength(0);
  });

  it("drops a Load more page that answers after the query changed (52 · W2)", async () => {
    const A = job({ id: "a", filename: "a.m4a" });
    const B = job({ id: "b", filename: "b.m4a" });
    const C = job({ id: "c", filename: "c.m4a" });
    let releaseMore: (r: Response) => void = () => {};
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (!url.startsWith("/api/jobs")) return Promise.resolve(json({}));
      if (url.includes("cursor=1")) return new Promise<Response>((res) => { releaseMore = res; });
      if (url.includes("q=budget")) return Promise.resolve(json({ items: [B], next_cursor: null }));
      return Promise.resolve(json({ items: [A], next_cursor: "1" }));
    }));
    render(<HistoryPage />);
    await screen.findByText("a.m4a");
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));

    // the owner retypes while page 2 is in flight
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await screen.findByText("b.m4a");

    await act(async () => {
      releaseMore(json({ items: [C], next_cursor: "2" }));
    });
    // the stale page is dropped whole: no rows, no cursor
    expect(screen.queryByText("c.m4a")).toBeNull();
    expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
    expect(screen.getByText("b.m4a")).toBeInTheDocument();
  });

  it("reports a failed Load more instead of pretending it worked (52 · W2)", async () => {
    let n = 0;
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (!url.startsWith("/api/jobs")) return Promise.resolve(json({}));
      n += 1;
      return n === 1 ? Promise.resolve(json({ items: [job({ id: "a", filename: "a.m4a" })], next_cursor: "1" })) : Promise.resolve(json({ error: "database is locked" }, 500));
    }));
    render(<HistoryPage />);
    await screen.findByText("a.m4a");
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load jobs: database is locked");
  });

  it("keeps Cancel and Retry visible on a phone, but Open/.txt stay behind the row/⋯ (52 · W3)", async () => {
    stub(undefined, [
      job({ id: "f1", filename: "fetching.m4a", status: "fetching", audio_sec: null, fetch_bytes: 10, fetch_total: 100 }),
      job({ id: "f2", filename: "failed.m4a", status: "failed", error: "unsupported codec" }),
    ]);
    render(<HistoryPage />);
    const cancel = await screen.findByRole("button", { name: "Cancel" });
    expect(cancel).toHaveClass("ract");
    expect(screen.getByRole("button", { name: "Retry" })).toHaveClass("ract");
    const phone = css.slice(css.indexOf("@media (max-width: 700px) {\n  /* -- 52a: four phone tabs"));
    expect(phone).toContain("#p-history .dt td:last-child .btn.ract { display: inline-flex; align-items: center; height: 40px; }");
    // the actions column grows for them instead of clipping at 44 px
    expect(phone).toContain("#p-history .dt tr { display: grid; grid-template-columns: minmax(0, 1fr) auto;");
  });

  it("keeps the error inline with Retry", async () => {
    let n = 0;
    stub((_url, init) => {
      if (body(init).job_id) return ++n === 1 ? json({ error: "the index is busy" }, 503) : json({ hits: many(5, 12), total: 12, recordings: 1, next_cursor: null });
      return json({ hits: many(3, 12), total: 12, recordings: 1, next_cursor: null });
    });
    render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    fireEvent.click(await screen.findByRole("button", { name: /Show 9 more in this recording/ }));
    const err = await screen.findByRole("alert");
    expect(err).toHaveTextContent("Couldn't load the rest: the index is busy");
    fireEvent.click(within(err).getByRole("button", { name: "Retry" }));
    await screen.findByRole("button", { name: /Show 7 more in this recording/ });
  });
});

// ---------------------------------------------------------------- change 41: search by meaning
const indexStatus = (o: Partial<IndexStatus> = {}): IndexStatus => ({
  state: "ready",
  recordings: 300,
  paragraphs: 1284,
  bytes: 14 * 1024 ** 2,
  built_at: new Date(Date.now() - 2 * 3600e3).toISOString(),
  progress: 1,
  done: 300,
  total: 300,
  model: "local multilingual",
  model_bytes: 240 * 1024 ** 2,
  error: null,
  enabled: true,
  ...o,
});

/** A meaning hit from the semantic index (no <mark>, no words in common with the query). */
const meaningHit = (o: Partial<SearchHit> = {}): SearchHit =>
  hit({ start: 1360, idx: 7, via: "meaning", snippet: "We agreed to open two backend roles once finance signs off.", ...o });

const emptySearch = { hits: [], total: 0, recordings: 0, by_meaning: 0, next_cursor: null };

/** One fetch handler for the History card + its index strip. */
function meaningStub(o: { status?: IndexStatus; search?: () => Response } = {}) {
  return stub((url, init) => {
    if (url === "/api/index/status") return json(indexStatus(o.status));
    if (url === "/api/index/build") return json(indexStatus({ ...o.status, state: "building", done: 0, progress: 0 }));
    if (url === "/api/index/stop") return json(indexStatus({ ...o.status, state: "ready" }));
    if (url === "/api/search/rebuild") return json(indexStatus(o.status));
    if (url === "/api/index" && init?.method === "DELETE") return new Response(null, { status: 204 });
    if (url === "/api/settings") return json({});
    if (url === "/api/search") return (o.search ?? (() => json(emptySearch)))();
    return json({});
  });
}

const lastSearchBody = (fetchMock: ReturnType<typeof stub>) => body(searchCalls(fetchMock).reverse()[0][1]);
const called = (fetchMock: ReturnType<typeof stub>, url: string) => fetchMock.mock.calls.some((c) => String(c[0]) === url);

describe("Search by meaning: the switch and its URL (change 41a)", () => {
  it("is off by default: no strip, no badges, the normal count line, no index request", async () => {
    const fetchMock = stub(() => json({ hits: [hit()], total: 1, recordings: 1, next_cursor: null }));
    const { container } = render(<HistoryPage />);
    expect(modeSwitch()).not.toBeChecked();
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await screen.findByText("1 match");
    expect(container.querySelector(".mk")).toBeNull();
    expect(screen.queryByText("Local index")).toBeNull();
    expect(called(fetchMock, "/api/index/status")).toBe(false);
    expect(lastSearchBody(fetchMock).mode).toBeUndefined();
    expect(container.querySelector(".smeta .right")).toHaveTextContent("newest first");
  });

  it("turning it on writes &by=meaning, remembers it per browser and asks for mode meaning", async () => {
    const fetchMock = stub(() => json({ hits: [hit()], total: 1, recordings: 1, next_cursor: null }));
    render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await screen.findByText("1 match");
    fireEvent.click(modeSwitch());
    await waitFor(() => expect(window.location.hash).toBe("#/history?q=budget&by=meaning"));
    expect(localStorage.getItem(MEANING_KEY)).toBe("1");
    await waitFor(() => expect(lastSearchBody(fetchMock).mode).toBe("meaning"));
    expect(screen.getByText(/Finds the same meaning, not just the same words/)).toBeInTheDocument();
  });

  it("honours a deep link: the mode is on and the request asks for meaning", async () => {
    window.history.replaceState(null, "", "#/history?q=budget&by=meaning");
    const fetchMock = stub(() => json({ hits: [hit()], total: 1, recordings: 1, next_cursor: null }));
    render(<HistoryPage />);
    expect(modeSwitch()).toBeChecked();
    await waitFor(() => expect(lastSearchBody(fetchMock)?.mode).toBe("meaning"));
  });

  it("a bare link opens in this browser's remembered mode", async () => {
    localStorage.setItem(MEANING_KEY, "1");
    stub(() => json({ hits: [hit()], total: 1, recordings: 1, next_cursor: null }));
    render(<HistoryPage />);
    expect(modeSwitch()).toBeChecked();
  });

  it("historyHref/parseHistoryFilters round-trip by=meaning", () => {
    expect(historyHref({ q: "budget", by: true })).toBe("#/history?q=budget&by=meaning");
    expect(parseHistoryFilters("q=budget&by=meaning")).toMatchObject({ q: "budget", by: true });
  });
});

describe("Mixed results: badges, count line and order (change 41b)", () => {
  it("shows word/meaning badges only when both kinds are present", async () => {
    window.history.replaceState(null, "", "#/history?q=budget&by=meaning");
    meaningStub({ search: () => json({ hits: [hit({ via: "word" }), meaningHit(), meaningHit({ start: 1500, idx: 9 })], total: 3, recordings: 1, by_meaning: 2, next_cursor: null }) });
    const { container } = render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await waitFor(() => expect(container.querySelectorAll(".mk").length).toBe(3));
    expect(container.querySelector(".smeta")).toHaveTextContent("2 by meaning");
    expect(container.querySelector(".smeta .right")).toHaveTextContent("best match first");
  });

  it("one kind only: no badges, and the note says what the meaning layer did", async () => {
    stub(() => json({ hits: [hit({ via: "word" }), hit({ start: 90, via: "word" })], total: 2, recordings: 1, by_meaning: 0, next_cursor: null }));
    const { container } = render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await waitFor(() => expect(container.querySelector(".smeta")).toHaveTextContent("2 matches"));
    expect(container.querySelector(".mk")).toBeNull();
  });

  it("helpers: mixed detection, the by-meaning count and the count-line note", () => {
    // kept from #41b: the pure rules the list depends on
    expect(isMixed([{ via: "word" }, { via: "meaning" }])).toBe(true);
    expect(isMixed([{ via: "word" }, { via: "word" }])).toBe(false);
    expect(meaningCount([{ via: "meaning" }], 4)).toBe(4);
    expect(meaningNote({ on: false, index: "ready", byMeaning: 0 })).toBe("newest first");
    expect(meaningNote({ on: true, index: "building", byMeaning: 0 })).toBe("word matches only for now");
  });

  it("no matches at all: the meaning copy replaces #35's hint", async () => {
    meaningStub({ search: () => json({ hits: [], total: 0, recordings: 0, by_meaning: 0, semantic: { used: true }, next_cursor: null }) });
    window.history.replaceState(null, "", "#/history?q=budget&by=meaning");
    render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await screen.findByText("No line has these words, and nothing in the index was close in meaning.");
  });
});

describe("The Local index strip, drawer and callout (change 41c/41d)", () => {
  const openMeaning = async (container: HTMLElement) => {
    fireEvent.change(searchInput(), { target: { value: "hiring" } });
    await waitFor(() => expect(window.location.hash).toBe("#/history?q=hiring"));
    fireEvent.click(modeSwitch());
    await waitFor(() => expect(container.querySelector(".idxbox") ?? document.querySelector(".sneed")).not.toBeNull());
  };

  it("ready: one status line, Details opens the five rows, Rebuild and Delete call the API", async () => {
    const fetchMock = meaningStub();
    const { container } = render(<HistoryPage />);
    await openMeaning(container);
    await screen.findByText("Local index");
    const strip = container.querySelector(".idx")!;
    expect(strip).toHaveTextContent("Local index · 300 recordings · 14.0 MB");
    expect(strip).toHaveTextContent(/built .* ago/);
    expect(container.querySelector(".pbar")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /Details/ }));
    expect(screen.getByRole("button", { name: /Details/ })).toHaveAttribute("aria-expanded", "true");
    const panel = container.querySelector(".idxpanel")!;
    expect(panel).toHaveTextContent("Built");
    expect(panel).toHaveTextContent("300 recordings");
    expect(panel).toHaveTextContent("1,284 paragraphs");
    expect(panel).toHaveTextContent("14.0 MB");
    expect(panel).toHaveTextContent("local multilingual");
    expect(panel).toHaveTextContent("~240 MB shipped with the app");
    expect(panel).toHaveTextContent("Nothing leaves this machine");

    fireEvent.click(within(panel as HTMLElement).getByRole("button", { name: "Rebuild index" }));
    await waitFor(() => expect(called(fetchMock, "/api/search/rebuild")).toBe(true));

    const panel2 = await waitFor(() => {
      const p = container.querySelector(".idxpanel");
      expect(p).not.toBeNull();
      return p as HTMLElement;
    });
    fireEvent.click(within(panel2).getByRole("button", { name: "Delete index" }));
    await waitFor(() => expect(called(fetchMock, "/api/index")).toBe(true));
  });

  it("building: percentage, progress bar and Stop", async () => {
    const fetchMock = meaningStub({
      status: indexStatus({ state: "building", progress: 0.41, done: 120, total: 300, built_at: null, eta_sec: 120 }),
      search: () => json({ hits: [hit({ via: "word" })], total: 1, recordings: 1, by_meaning: 0, mode: "meaning", semantic: { used: false, reason: "building" }, next_cursor: null }),
    });
    const { container } = render(<HistoryPage />);
    await openMeaning(container);
    const strip = await waitFor(() => {
      const el = container.querySelector(".idx");
      expect(el).toHaveTextContent("Building index · 41% · 120 of 300 recordings");
      return el as HTMLElement;
    });
    expect(strip).toHaveTextContent("about 2 min left");
    expect(strip).not.toHaveAttribute("aria-live");
    expect(container.querySelector(".sr[role=status]")).not.toBeNull();
    expect(container.querySelector(".pbar i")).toHaveStyle({ width: "41%" });
    expect(container.querySelector(".smeta .right")).toHaveTextContent("word matches only for now");

    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(called(fetchMock, "/api/index/stop")).toBe(true));
  });

  it("error: the backend's sentence, red, with Retry", async () => {
    const fetchMock = meaningStub({ status: indexStatus({ state: "error", built_at: null, error: "the database is out of space" }) });
    const { container } = render(<HistoryPage />);
    await openMeaning(container);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't build the index — the database is out of space.");
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(called(fetchMock, "/api/index/build")).toBe(true));
  });

  it("no index yet: the callout states the baked model and the opt-in, Build enables the mode and builds, Turn off closes it", async () => {
    const fetchMock = meaningStub({
      status: indexStatus({ state: "none", recordings: 0, paragraphs: 0, bytes: 0, built_at: null, progress: 0, done: 0, enabled: false }),
      search: () => json({ hits: [hit({ via: "word" })], total: 1, recordings: 1, by_meaning: 0, mode: "meaning", semantic: { used: false, reason: "none" }, next_cursor: null }),
    });
    const { container } = render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "hiring" } });
    await waitFor(() => expect(window.location.hash).toBe("#/history?q=hiring"));
    fireEvent.click(modeSwitch());

    await screen.findByText("Search by meaning needs a local index");
    expect(container.querySelector(".idxbox")).toBeNull();
    expect(screen.getByText("Nothing leaves this machine.")).toBeInTheDocument();
    expect(screen.getByText(/\(~240 MB\) ships with the app — nothing is downloaded at run time/)).toBeInTheDocument();
    expect(screen.getByText("Build index also turns on meaning search for this app.")).toBeInTheDocument();
    expect(container.querySelector(".smeta .right")).toHaveTextContent("word matches only");

    fireEvent.click(screen.getByRole("button", { name: "Build index" }));
    await waitFor(() => expect(called(fetchMock, "/api/settings")).toBe(true));
    await waitFor(() => expect(called(fetchMock, "/api/index/build")).toBe(true));
    const settings = JSON.parse(String(fetchMock.mock.calls.find((c) => String(c[0]) === "/api/settings")![1]!.body));
    expect(settings).toEqual({ search_semantic: true });
  });

  it("no opt-in clause when meaning search is already on", async () => {
    meaningStub({ status: indexStatus({ state: "none", recordings: 0, paragraphs: 0, bytes: 0, built_at: null, progress: 0, done: 0, enabled: true }) });
    render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "hiring" } });
    await waitFor(() => expect(window.location.hash).toBe("#/history?q=hiring"));
    fireEvent.click(modeSwitch());
    await screen.findByText("Search by meaning needs a local index");
    expect(screen.queryByText("Build index also turns on meaning search for this app.")).toBeNull();
  });

  it("Turn off closes the mode without touching the index", async () => {
    const fetchMock = meaningStub({ status: indexStatus({ state: "none" }) });
    const { container } = render(<HistoryPage />);
    fireEvent.change(searchInput(), { target: { value: "hiring" } });
    await waitFor(() => expect(window.location.hash).toBe("#/history?q=hiring"));
    fireEvent.click(modeSwitch());
    await screen.findByText("Search by meaning needs a local index");

    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    expect(modeSwitch()).not.toBeChecked();
    expect(screen.queryByText("Search by meaning needs a local index")).toBeNull();
    expect(container.querySelector(".idxbox")).toBeNull();
    expect(localStorage.getItem(MEANING_KEY)).toBe("0");
    expect(called(fetchMock, "/api/index/build")).toBe(false);
  });

  it("a partial 202 starts the bar at 0%, not the previous build's 100% (52 · D5)", async () => {
    let building = false;
    const fetchMock = stub((url) => {
      if (url === "/api/index/status") {
        return json(building ? indexStatus({ state: "building", progress: 0, done: 0, built_at: null }) : indexStatus());
      }
      if (url === "/api/search/rebuild") {
        building = true;
        return json({ started: true, state: "building" });
      }
      if (url === "/api/search") return json(emptySearch);
      return json({});
    });
    const { container } = render(<HistoryPage />);
    await openMeaning(container);
    await screen.findByText("Local index");
    fireEvent.click(screen.getByRole("button", { name: /Details/ }));
    fireEvent.click(within(container.querySelector(".idxpanel") as HTMLElement).getByRole("button", { name: "Rebuild index" }));
    await waitFor(() => expect(called(fetchMock, "/api/search/rebuild")).toBe(true));
    await waitFor(() => expect(container.querySelector(".idx")).toHaveTextContent("0% · 0 of 300 recordings"));
    expect(container.querySelector(".pbar i")).toHaveStyle({ width: "0%" });
  });

  it("normalises both status shapes and derives the percentage", () => {
    const consoleShape = normaliseIndexStatus({ state: "building", recordings: 12, paragraphs: 40, bytes: 2048, progress: 0.41, done: 12, total: 30 });
    expect(consoleShape).toMatchObject({ state: "building", recordings: 12, paragraphs: 40, bytes: 2048, progress: 0.41 });
    expect(progressPct(consoleShape)).toBe(41);

    const searchShape = normaliseIndexStatus({ enabled: true, state: "building", model: "local multilingual", jobs: 3, chunks: 9, size_bytes: 100, building: { done: 3, total: 12 } });
    expect(searchShape).toMatchObject({ recordings: 3, paragraphs: 9, bytes: 100, done: 3, total: 12 });
    expect(progressPct(searchShape)).toBe(25);
    expect(normaliseIndexStatus({ state: "building" }, searchShape)).toMatchObject({ recordings: 3, total: 12, model: "local multilingual" });
    const readyRaw = normaliseIndexStatus({ state: "ready", jobs: 300, chunks: 1284, size_bytes: 100, building: null });
    expect(readyRaw.total).toBe(300);
    expect(normaliseIndexStatus({ state: "building" }, readyRaw)).toMatchObject({ done: 0, total: 300 });
    expect(estimateEta({ ...searchShape, eta_sec: 120 }, null, 0)).toBe(120);
    expect(estimateEta(searchShape, null, 0)).toBeNull();
  });

  it("polls fast while this page sees a build, slowly otherwise, and never after unmount", async () => {
    vi.useFakeTimers();
    try {
      const fetchMock = stub(() => json(indexStatus({ state: "building", progress: 0.1, done: 10, total: 100, built_at: null })));
      window.history.replaceState(null, "", "#/history?by=meaning");
      const { unmount } = render(<HistoryPage />);
      await act(async () => {
        await Promise.resolve();
      });
      await act(async () => {
        await Promise.resolve();
      });
      const statusCalls = () => fetchMock.mock.calls.filter((c) => String(c[0]) === "/api/index/status").length;
      expect(statusCalls()).toBe(1);
      await act(async () => {
        vi.advanceTimersByTime(2000);
      });
      expect(statusCalls()).toBe(2);
      unmount();
      await act(async () => {
        vi.advanceTimersByTime(6000);
      });
      expect(statusCalls()).toBe(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("#69: with a ready index there is no timer poll; a build started elsewhere arrives as a search_index change", async () => {
    vi.useFakeTimers();
    try {
      const fetchMock = stub(() => json(indexStatus()));
      window.history.replaceState(null, "", "#/history?by=meaning");
      const { unmount } = render(<HistoryPage />);
      await act(async () => {
        await Promise.resolve();
      });
      await act(async () => {
        await Promise.resolve();
      });
      const statusCalls = () => fetchMock.mock.calls.filter((c) => String(c[0]) === "/api/index/status").length;
      expect(statusCalls()).toBe(1);
      await act(async () => {
        vi.advanceTimersByTime(INDEX_POLL_MS);
      });
      expect(statusCalls()).toBe(1);
      await act(async () => {
        vi.advanceTimersByTime(INDEX_SLOW_POLL_MS * 4);
      });
      expect(statusCalls()).toBe(1);
      emitChange("search_index");
      await act(async () => {
        vi.advanceTimersByTime(CHANGE_DEBOUNCE_MS);
      });
      expect(statusCalls()).toBe(2);
      unmount();
    } finally {
      vi.useRealTimers();
    }
  });
});
