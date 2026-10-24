import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { IndexStatus, JobDetail, SearchHit } from "../api/types";
import { JobCard } from "../components/JobCard";
import { MobileTabs, Sidebar } from "../components/Shell";
import { jumpIndex } from "../components/Transcript";
import { hrefFor, parseHash } from "../lib/router";
import {
  DEFAULT_SEARCH,
  MEANING_KEY,
  groupHits,
  hitMeta,
  isMixed,
  isSearchable,
  markedSnippet,
  meaningCount,
  meaningNote,
  mergeHits,
  parseSearchFilters,
  rangeForSince,
  readMeaningPref,
  recordingBody,
  rememberJump,
  searchBody,
  searchHref,
  sinceForRange,
  writeMeaningPref,
} from "../lib/search";
import { estimateEta, INDEX_POLL_MS, INDEX_SLOW_POLL_MS, normaliseIndexStatus, progressPct } from "../lib/localIndex";
import { SearchResults } from "../components/SearchResults";
import { HistoryPage } from "../pages/History";
import { SearchPage } from "../pages/Search";

// Read the real stylesheet (Vitest stubs CSS imports with css:false).
const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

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

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>;

function stub(handler: Handler = () => json({ hits: [], total: 0, recordings: 0, next_cursor: null })) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => handler(String(input), init));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

const body = (init?: RequestInit) => JSON.parse(String(init?.body));

const searchInput = () => screen.getByLabelText("Search all transcripts");
const snippetLinksOf = () => screen.queryAllByRole("link", { name: /^Open Weekly sync\.m4a at / });
/** `n` hits for one recording, all claiming `matched` matches in that recording. */
const many = (n: number, matched = n, start0 = 60) =>
  Array.from({ length: n }, (_, i) => hit({ start: start0 + i * 60, idx: i, matched }));

beforeEach(() => {
  localStorage.clear();
  window.history.replaceState(null, "", "#/search");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("router: search page and ?t= (change 35)", () => {
  it("parses #/search with its query and filters", () => {
    expect(parseHash("#/search")).toMatchObject({ page: "search", jobId: null, t: null });
    expect(parseHash("#/search?q=budget")).toMatchObject({ page: "search", q: "budget" });
    expect(parseHash("#/search?q=%D8%A7%D9%84%D9%85%D9%8A%D8%B2%D8%A7%D9%86%D9%8A%D8%A9&lang=ar&range=30d&filtered=1")).toMatchObject({
      page: "search",
      q: "الميزانية",
      lang: "ar",
      range: "30d",
      filtered: true,
    });
    // unknown values fall back to the page's defaults
    expect(parseHash("#/search?lang=de&range=2y").lang).toBeUndefined();
    expect(parseHash("#/search?lang=de&range=2y").range).toBeUndefined();
    expect(parseHash("#/search?filtered=0").filtered).toBeUndefined();
  });

  it("maps a legacy since= back to the preset chip it came from", () => {
    const now = new Date("2026-10-23T12:00:00Z");
    expect(parseSearchFilters("since=2026-10-16T12:00:00Z", now).range).toBe("7d");
    expect(parseSearchFilters("since=2026-09-23T12:00:00Z", now).range).toBe("30d");
    expect(parseSearchFilters("since=2025-10-23T12:00:00Z", now).range).toBe("1y");
    expect(rangeForSince("2026-10-23T11:00:00Z", now)).toBeNull();
    expect(rangeForSince("nonsense", now)).toBeNull();
  });

  it("parses ?t= on a job and ignores junk", () => {
    expect(parseHash("#/job/abc?t=812.4")).toMatchObject({ page: "transcribe", jobId: "abc", t: 812.4 });
    expect(parseHash("#/job/abc?t=0").t).toBe(0);
    expect(parseHash("#/job/abc").t).toBeNull();
    expect(parseHash("#/job/abc?t=oops").t).toBeNull();
    expect(parseHash("#/job/abc?t=-3").t).toBeNull();
    // a normal job opening keeps its hash
    expect(hrefFor.job("abc")).toBe("#/job/abc");
  });

  it("builds the search and jump links", () => {
    expect(hrefFor.search()).toBe("#/search");
    expect(hrefFor.search(" budget ")).toBe("#/search?q=budget");
    expect(hrefFor.job("a b", 812.44)).toBe("#/job/a%20b?t=812.4");
    expect(searchHref({ q: "budget", lang: "ar", range: "30d", filtered: true })).toBe(
      "#/search?q=budget&lang=ar&range=30d&filtered=1",
    );
    expect(searchHref({ q: "", range: "any", filtered: false })).toBe("#/search");
  });
});

describe("search filters → POST /api/search body", () => {
  const now = new Date("2026-10-21T15:00:00Z");
  it("sends the query, filters and page size", () => {
    expect(searchBody({ q: " budget ", lang: "", range: "any", filtered: false }, undefined, now)).toEqual({
      q: "budget",
      include_filtered: false,
      limit: 20,
    });
    const b = searchBody({ q: "x", lang: "ar", range: "7d", filtered: true }, "c1", now);
    expect(b).toMatchObject({ q: "x", language: "ar", include_filtered: true, limit: 20, cursor: "c1" });
    expect(b.since).toBe(new Date("2026-10-14T15:00:00Z").toISOString());
  });
  it("Any time means no since; 30d and 1y are calendar-based", () => {
    expect(sinceForRange("any", now)).toBeUndefined();
    expect(sinceForRange("30d", now)).toBe(new Date("2026-09-21T15:00:00Z").toISOString());
    expect(sinceForRange("1y", now)).toBe(new Date("2025-10-21T15:00:00Z").toISOString());
  });
});

describe("search result helpers", () => {
  it("groups hits by recording, keeping the backend's newest-first order", () => {
    const older = hit({ job_id: "b", start: 20, filename: "Other.m4a", created_at: new Date(2026, 8, 1).toISOString() });
    const groups = groupHits([hit({ job_id: "a", start: 10 }), older, hit({ job_id: "a", start: 30 })]);
    expect(groups.map((g) => g.job_id)).toEqual(["a", "b"]);
    expect(groups[0].hits.map((h) => h.start)).toEqual([10, 30]);
    expect(groups[1].filename).toBe("Other.m4a");
    // the UI never re-sorts: the backend's order is the order
    expect(groupHits([older, hit({ job_id: "a", start: 10 })]).map((g) => g.job_id)).toEqual(["b", "a"]);
  });

  it("splits the backend's <mark> snippet and decodes its escaped text", () => {
    const parts = markedSnippet("The <mark>budget</mark> for Q4 is approved.");
    expect(parts).toEqual([{ text: "The " }, { text: "budget", mark: true }, { text: " for Q4 is approved." }]);
    expect(markedSnippet("…ناقشنا الـ <mark>budget</mark> مع الفريق…").filter((p) => p.mark)).toEqual([{ text: "budget", mark: true }]);
    expect(markedSnippet("no match here")).toEqual([{ text: "no match here" }]);
    // a transcript containing markup stays text: only the backend's own markers become <mark>
    expect(markedSnippet("&lt;script&gt; &amp; <mark>budget</mark>")).toEqual([
      { text: "<script> & " },
      { text: "budget", mark: true },
    ]);
  });

  it("only searches once the query has a word of 2+ characters", () => {
    expect(isSearchable("budget")).toBe(true);
    expect(isSearchable(" ab ")).toBe(true);
    expect(isSearchable("a")).toBe(false);
    expect(isSearchable("a b")).toBe(false);
    expect(isSearchable("  ")).toBe(false);
  });

  it("counts an Arabic name with harakat as one word (marks are not separators)", () => {
    // `\p{L}` excludes combining marks: splitting as written leaves four 1-char fragments
    expect(isSearchable("مُحَمَّد")).toBe(true);
    expect(isSearchable("مُ")).toBe(false);
    expect(isSearchable("مُحَمَّد عَلِي")).toBe(true);
  });

  it("merges a recording's extra hits in order, dropping duplicates", () => {
    const base = [hit({ start: 10 }), hit({ start: 20 })];
    expect(mergeHits(base, [hit({ start: 20 }), hit({ start: 30 })]).map((h) => h.start)).toEqual([10, 20, 30]);
    // a different recording is not a duplicate of the same start time
    expect(mergeHits(base, [hit({ start: 10, job_id: "other" })])).toHaveLength(3);
  });

  it("dedupes on idx, so 2-channel segments that share a start are both kept", () => {
    const base = [hit({ start: 10, idx: 4 })];
    // same segment (same idx) is a duplicate even if the start moved by a rounding
    expect(mergeHits(base, [hit({ start: 10.2, idx: 4 })])).toHaveLength(1);
    // a different segment that starts at the same second is not
    const both = mergeHits(base, [hit({ start: 10, idx: 5, speaker: "others" })]);
    expect(both.map((h) => h.idx)).toEqual([4, 5]);
    // no idx (older backend): the start is the fallback
    expect(mergeHits([hit({ start: 10 })], [hit({ start: 10 })])).toHaveLength(1);
  });

  it("builds the one-recording request for 'Show N more'", () => {
    const now = new Date("2026-10-21T15:00:00Z");
    expect(recordingBody({ q: " budget ", lang: "ar", range: "7d", filtered: true }, "j1", now)).toEqual({
      q: "budget",
      language: "ar",
      since: new Date("2026-10-14T15:00:00Z").toISOString(),
      include_filtered: true,
      job_id: "j1",
      per_recording: 50,
    });
  });

  it("formats the group meta and jumps to the containing segment", () => {
    expect(hitMeta(hit())).toBe("26 Oct · 14:02 · whisper-large-v3 · English · 26:14");
    expect(hitMeta(hit({ language: "ar", model: null, audio_sec: null }))).toBe("26 Oct · 14:02 · Arabic");
    const segs = [{ idx: 0, start: 0, end: 4, text: "a" }, { idx: 1, start: 800, end: 820, text: "b" }];
    expect(jumpIndex(segs, 812.4)).toBe(1);
    expect(jumpIndex(segs, -5)).toBe(0);
    expect(jumpIndex(segs, 9999)).toBe(1);
    expect(jumpIndex([], 1)).toBe(-1);
  });
});

describe("Search page states (change 35a)", () => {
  it("before typing: the empty state, no count line and no request", () => {
    const fetchMock = stub();
    render(<SearchPage />);
    expect(screen.getByText("Search every transcript")).toBeInTheDocument();
    expect(screen.getByText("Words and names, Arabic or English. A result opens the recording at the moment it was said.")).toBeInTheDocument();
    expect(screen.getByText("Every finished transcript is searched, even when its audio has been deleted.")).toBeInTheDocument();
    expect(document.querySelector(".smeta")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("debounces, shows the skeleton, then groups the first 3 snippets of a recording", async () => {
    let release: (r: Response) => void = () => {};
    const fetchMock = stub((_url, init) => {
      if (body(init).cursor) return json({ hits: [hit({ job_id: "j2", filename: "Other.m4a", start: 5 })], total: 48, recordings: 4, next_cursor: null });
      return new Promise<Response>((res) => { release = res; });
    });
    const { container } = render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(body((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1])).toMatchObject({ q: "budget", limit: 20 });
    expect(screen.getByText("Searching…")).toBeInTheDocument();
    expect(container.querySelector(".sres")).toHaveAttribute("aria-busy", "true");
    expect(container.querySelectorAll(".skg")).toHaveLength(3);

    await act(async () => {
      release(json({ hits: many(3, 12), total: 48, recordings: 4, next_cursor: "c2" }));
    });

    expect(screen.getByText("Weekly sync.m4a")).toBeInTheDocument();
    expect(screen.getByText("12 matches")).toBeInTheDocument();
    expect(screen.getByText("26 Oct · 14:02 · whisper-large-v3 · English · 26:14")).toBeInTheDocument();
    expect(container.querySelector(".smeta")).toHaveTextContent("48 results in 4 recordings");
    const snippetLinks = snippetLinksOf();
    expect(snippetLinks).toHaveLength(3);
    // each snippet is one link that opens the recording at that second
    expect(snippetLinks[0]).toHaveAttribute("href", "#/job/j1?t=60");
    // the link's name is the hidden prefix + the snippet, so a screen reader hears the match
    expect(snippetLinks[0]).toHaveAccessibleName(/Open Weekly sync\.m4a at 01:00: The budget for Q4/);
    expect(container.querySelectorAll(".stxt mark").length).toBeGreaterThan(0);

    // footer pagination + cursor (page 2 adds a second recording)
    expect(screen.getByText("Showing 3 of 48 results")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show more results" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(body((fetchMock.mock.calls[1] as unknown as [string, RequestInit])[1])).toMatchObject({ q: "budget", cursor: "c2" });
    expect(await screen.findByText("Other.m4a")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show more results" })).toBeNull();
  });

  it("drops a page-2 answer that belongs to a query the user already replaced", async () => {
    let releaseOld: (r: Response) => void = () => {};
    const fetchMock = stub((_url, init) => {
      const b = body(init);
      if (b.cursor) return new Promise<Response>((res) => { releaseOld = res; });
      if (b.q === "old") {
        return json({ hits: [hit({ job_id: "old", filename: "Old.m4a", start: 1 })], total: 40, recordings: 2, next_cursor: "c2" });
      }
      return json({ hits: [hit({ job_id: "new", filename: "New.m4a", start: 2 })], total: 1, recordings: 1, next_cursor: null });
    });
    render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "old" } });
    await screen.findByText("Old.m4a");
    fireEvent.click(screen.getByRole("button", { name: "Show more results" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));

    // the user retypes before page 2 lands
    fireEvent.change(searchInput(), { target: { value: "new" } });
    await screen.findByText("New.m4a");

    await act(async () => {
      releaseOld(json({ hits: [hit({ job_id: "stale", filename: "Stale.m4a", start: 3 })], total: 40, recordings: 2, next_cursor: "c9" }));
    });
    // no stale row, no stale cursor
    expect(screen.queryByText("Stale.m4a")).toBeNull();
    expect(screen.queryByRole("button", { name: "Show more results" })).toBeNull();
    expect(screen.getByText("New.m4a")).toBeInTheDocument();
  });

  it("sends the language, range and filtered switch, and says so in the count line", async () => {
    const fetchMock = stub(() => json({ hits: [hit()], total: 1, recordings: 1, next_cursor: null }));
    const { container } = render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByRole("button", { name: "Arabic" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(body((fetchMock.mock.calls[1] as unknown as [string, RequestInit])[1])).toMatchObject({ language: "ar" });

    fireEvent.change(screen.getByLabelText("Date range"), { target: { value: "30d" } });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
    expect(body((fetchMock.mock.calls[2] as unknown as [string, RequestInit])[1]).since).toBeTruthy();

    fireEvent.click(screen.getByLabelText("Include filtered lines"));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
    expect(body((fetchMock.mock.calls[3] as unknown as [string, RequestInit])[1])).toMatchObject({ include_filtered: true });
    expect(container.querySelector(".smeta")).toHaveTextContent("· includes hidden filler lines");
    expect(container.querySelector(".smeta")).toHaveTextContent("1 result in 1 recording");
  });

  it("no results: the query is echoed and the filler hint follows the switch", async () => {
    stub();
    render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "budgetary" } });
    await screen.findByText("No matches for “budgetary”");
    expect(screen.getByText(/Try a shorter word — search matches the start of words/)).toBeInTheDocument();
    expect(screen.getByText("Lines hidden as Whisper filler are not searched — include them above.")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Include filtered lines"));
    await screen.findByText("Lines hidden as Whisper filler are not searched.");
    expect(document.querySelector(".smeta")).toBeNull();
  });

  it("error: one alert row with Retry that repeats the same search", async () => {
    let n = 0;
    const fetchMock = stub(() => (++n === 1 ? json({ error: "the index is being rebuilt (2 of 4 recordings)" }, 503) : json({ hits: [hit()], total: 1, recordings: 1, next_cursor: null })));
    render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't search: the index is being rebuilt (2 of 4 recordings).");
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(screen.getByText("Weekly sync.m4a")).toBeInTheDocument();
  });

  it("Arabic snippets are RTL with lang=ar, timestamps stay LTR", async () => {
    stub(() => json({ hits: [hit({ snippet: "…ناقشنا الـ <mark>budget</mark> مع فريق المنتج…", language: "ar", matched: 1 })], total: 1, recordings: 1, next_cursor: null }));
    const { container } = render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await screen.findByText("1 match");
    const text = container.querySelector(".stxt")!;
    expect(text).toHaveAttribute("dir", "rtl");
    expect(text).toHaveAttribute("lang", "ar");
    expect(container.querySelector(".tchip")).toHaveTextContent("13:32");
  });

  it("keeps the query in the URL with replaceState", async () => {
    stub();
    render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await waitFor(() => expect(window.location.hash).toBe("#/search?q=budget"));
  });

  it("clear empties the box and the URL", async () => {
    stub();
    render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await waitFor(() => expect(window.location.hash).toBe("#/search?q=budget"));
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(searchInput()).toHaveValue("");
    await waitFor(() => expect(window.location.hash).toBe("#/search"));
    expect(screen.getByText("Search every transcript")).toBeInTheDocument();
  });
});

describe("Show N more in this recording (S3 follow-up)", () => {
  const firstPage = () => json({ hits: many(3, 12), total: 12, recordings: 1, next_cursor: null });

  it("asks for the whole recording, appends the new hits once, then drops the control", async () => {
    const fetchMock = stub((_url, init) =>
      body(init).job_id ? json({ hits: many(12, 12), total: 12, recordings: 1, next_cursor: null }) : firstPage(),
    );
    render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await screen.findByText("12 matches");
    expect(snippetLinksOf()).toHaveLength(3);

    fireEvent.click(screen.getByRole("button", { name: /Show 9 more in this recording/ }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    // one recording, every match, no page size and no cursor
    expect(body((fetchMock.mock.calls[1] as unknown as [string, RequestInit])[1])).toEqual({
      q: "budget",
      include_filtered: false,
      job_id: "j1",
      per_recording: 50,
    });
    await waitFor(() => expect(snippetLinksOf()).toHaveLength(12));
    // the 3 already shown came back in the answer and were dropped by start
    expect(new Set(snippetLinksOf().map((a) => a.getAttribute("href"))).size).toBe(12);
    expect(screen.getByText("12 matches")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /more in this recording/ })).toBeNull();
  });

  it("shows a loading state on the expander", async () => {
    let release: (r: Response) => void = () => {};
    const fetchMock = stub((_url, init) =>
      body(init).job_id ? new Promise<Response>((res) => { release = res; }) : firstPage(),
    );
    render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await screen.findByText("12 matches");
    fireEvent.click(screen.getByRole("button", { name: /Show 9 more in this recording/ }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    const btn = screen.getByRole("button", { name: "Loading…" });
    expect(btn).toBeDisabled();
    expect(btn).toHaveAttribute("aria-busy", "true");
    await act(async () => {
      release(json({ hits: many(12, 12), total: 12, recordings: 1, next_cursor: null }));
    });
    expect(snippetLinksOf()).toHaveLength(12);
  });

  it("says how many matches the per-recording cap leaves out", async () => {
    // 60 matches, the API sends at most 50 snippets for one recording
    const fetchMock = stub((_url, init) =>
      body(init).job_id
        ? json({ hits: many(50, 60), total: 60, recordings: 1, next_cursor: null })
        : json({ hits: many(3, 60), total: 60, recordings: 1, next_cursor: null }),
    );
    render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await screen.findByText("60 matches");
    fireEvent.click(screen.getByRole("button", { name: /Show 57 more in this recording/ }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(await screen.findByText("+10 not shown")).toBeInTheDocument();
    expect(snippetLinksOf()).toHaveLength(50);
    expect(screen.queryByRole("button", { name: /more in this recording/ })).toBeNull();
    // the chip still counts every match
    expect(screen.getByText("60 matches")).toBeInTheDocument();
  });

  it("keeps the error inline with Retry", async () => {
    let n = 0;
    const fetchMock = stub((_url, init) => {
      if (!body(init).job_id) return firstPage();
      return ++n === 1
        ? json({ error: "the index is busy" }, 503)
        : json({ hits: many(12, 12), total: 12, recordings: 1, next_cursor: null });
    });
    render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await screen.findByText("12 matches");
    fireEvent.click(screen.getByRole("button", { name: /Show 9 more in this recording/ }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't load the rest: the index is busy");
    expect(snippetLinksOf()).toHaveLength(3);
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
    await waitFor(() => expect(snippetLinksOf()).toHaveLength(12));
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("jump from a search hit (change 35d)", () => {
  const detail = {
    id: "j1",
    status: "done",
    filename: "Weekly sync.m4a",
    audio_sec: 1000,
    audio_available: true,
    segment_count: 3,
    created_at: new Date(2026, 9, 26, 14, 2).toISOString(),
    language: "en",
    documents: { status: "none", error: null, files: [] },
    segments: [
      { idx: 0, start: 0, end: 4, text: "Okay so before we start." },
      { idx: 1, start: 800, end: 820, text: "The budget for Q4 is approved." },
      { idx: 2, start: 900, end: 910, text: "Good, and the tiles stay." },
    ],
  } as unknown as JobDetail;

  it("opens in Timestamps, seeks paused, focuses and highlights the segment, and notes the query", () => {
    localStorage.setItem("transcriptView", "full");
    rememberJump("budget", 812.4);
    const play = vi.spyOn(window.HTMLMediaElement.prototype, "play");
    const { container } = render(<JobCard job={detail} onNew={() => {}} at={812.4} />);

    expect(screen.getByRole("button", { name: "Timestamps" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Full text" })).toHaveAttribute("aria-pressed", "false");
    expect(container.querySelector(".jumpnote")).toHaveTextContent("Opened at 13:32 · “budget”");

    const li = container.querySelector("li.jump")!;
    expect(li).toHaveTextContent("The budget for Q4 is approved.");
    expect(li).toHaveAttribute("tabindex", "-1");
    expect(li).toHaveFocus();
    expect(container.querySelectorAll("li.jump")).toHaveLength(1);

    // paused: the player seeks but never plays
    expect(container.querySelector("audio")!.currentTime).toBe(812.4);
    expect(play).not.toHaveBeenCalled();
    play.mockRestore();
  });

  it("dismissing the note clears ?t= and the highlight", () => {
    window.history.replaceState(null, "", "#/job/j1?t=812.4");
    rememberJump("budget", 812.4);
    const { container } = render(<JobCard job={detail} onNew={() => {}} at={812.4} />);
    fireEvent.click(within(container.querySelector(".jumpnote") as HTMLElement).getByRole("button", { name: "Dismiss" }));
    expect(container.querySelector(".jumpnote")).toBeNull();
    expect(container.querySelector("li.jump")).toBeNull();
    expect(window.location.hash).toBe("#/job/j1");
  });

  it("a normal job opening is unchanged (no note, no highlight)", () => {
    rememberJump("budget", 812.4);
    const { container } = render(<JobCard job={detail} onNew={() => {}} at={null} />);
    expect(container.querySelector(".jumpnote")).toBeNull();
    expect(container.querySelector("li.jump")).toBeNull();
  });

  it("a t past the last segment uses the last one; the query only shows for its own jump", () => {
    rememberJump("budget", 812.4);
    const { container } = render(<JobCard job={detail} onNew={() => {}} at={9999} />);
    expect(container.querySelector(".jumpnote")).toHaveTextContent("Opened at 2:46:39");
    expect(container.querySelector(".jumpnote")).not.toHaveTextContent("budget");
    expect(container.querySelector("li.jump")).toHaveTextContent("Good, and the tiles stay.");
  });
});

describe("nav and phone tabs (change 35a/35e)", () => {
  it("puts Search between History and System on both navs", () => {
    render(
      <>
        <Sidebar page="search" />
        <MobileTabs page="search" />
      </>,
    );
    const labels = ["Transcribe", "History", "Search", "System", "API"];
    const nav = screen.getByRole("navigation", { name: "Pages" });
    expect(within(nav).getAllByRole("link").map((a) => a.textContent)).toEqual(labels);
    const tabs = screen.getByRole("navigation", { name: "Pages (compact)" });
    expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(labels);
    expect(within(tabs).getAllByRole("link")).toHaveLength(5);
    expect(within(tabs).getByRole("link", { name: "Search" })).toHaveAttribute("href", "#/search");
    expect(within(tabs).getByRole("link", { name: "Search" })).toHaveAttribute("aria-current", "page");
  });

  it("five tabs fit 390 px: 11 px tab padding and a 3 px gap", () => {
    expect(css).toMatch(/\.mtabs \{[^}]*gap: 3px[^}]*padding: 8px 12px/);
    expect(css).toMatch(/\.mtabs a \{[^}]*padding: 0 11px/);
  });
});

describe("History links to the Search page (change 35c)", () => {
  it("shows a Search transcripts link in the All jobs header, hidden on a phone", async () => {
    stub((url) => (url.startsWith("/api/jobs") ? json({ items: [], next_cursor: null }) : json([])));
    render(<HistoryPage />);
    const link = await screen.findByRole("link", { name: "Search transcripts" });
    expect(link).toHaveAttribute("href", "#/search");
    expect(link).toHaveClass("srchlink");
    // the file-name field keeps its own copy
    expect(screen.getByPlaceholderText("Search file names")).toBeInTheDocument();
    expect(css).toMatch(/\.srchlink \{ display: none; \}/);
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
  hit({
    start: 1360,
    idx: 7,
    via: "meaning",
    snippet: "We agreed to open two backend roles once finance signs off.",
    ...o,
  });

const emptySearch = { hits: [], total: 0, recordings: 0, by_meaning: 0, next_cursor: null };

/** One fetch handler for the Search page + its index strip. */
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

const modeSwitch = () => screen.getByRole("switch", { name: "Search by meaning" });
const lastSearchBody = (fetchMock: ReturnType<typeof stub>) =>
  body(([...fetchMock.mock.calls].reverse().find((c) => String(c[0]) === "/api/search") as unknown as [string, RequestInit])[1]);
const called = (fetchMock: ReturnType<typeof stub>, url: string) => fetchMock.mock.calls.some((c) => String(c[0]) === url);

describe("Search by meaning: the switch and its URL (change 41a)", () => {
  it("is off by default: no strip, no badges, #35's count line, no index request", async () => {
    const fetchMock = stub(() => json({ hits: [hit()], total: 1, recordings: 1, next_cursor: null }));
    const { container } = render(<SearchPage />);
    expect(modeSwitch()).not.toBeChecked();
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await screen.findByText("Weekly sync.m4a");
    expect(lastSearchBody(fetchMock)).not.toHaveProperty("mode");
    expect(container.querySelector(".idxbox")).toBeNull();
    expect(container.querySelector(".mk")).toBeNull();
    expect(container.querySelector(".smeta .right")).toHaveTextContent("newest first");
    expect(called(fetchMock, "/api/index/status")).toBe(false);
  });

  it("turning it on writes &by=meaning, remembers it per browser and asks for mode meaning", async () => {
    const fetchMock = meaningStub();
    render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await waitFor(() => expect(window.location.hash).toBe("#/search?q=budget"));

    fireEvent.click(modeSwitch());
    expect(modeSwitch()).toBeChecked();
    await waitFor(() => expect(window.location.hash).toBe("#/search?q=budget&by=meaning"));
    expect(localStorage.getItem(MEANING_KEY)).toBe("1");
    expect(readMeaningPref()).toBe(true);

    await waitFor(() => expect(lastSearchBody(fetchMock).mode).toBe("meaning"));

    fireEvent.click(modeSwitch());
    expect(modeSwitch()).not.toBeChecked();
    expect(localStorage.getItem(MEANING_KEY)).toBe("0");
    await waitFor(() => expect(window.location.hash).toBe("#/search?q=budget"));
  });

  it("honours a deep link: the mode is on and the request asks for meaning", async () => {
    window.history.replaceState(null, "", "#/search?q=budget&by=meaning");
    const fetchMock = meaningStub();
    render(<SearchPage />);
    expect(modeSwitch()).toBeChecked();
    await waitFor(() => expect(lastSearchBody(fetchMock).mode).toBe("meaning"));
    expect(window.location.hash).toBe("#/search?q=budget&by=meaning");
  });

  it("a bare link opens in this browser's remembered mode", async () => {
    writeMeaningPref(true);
    const fetchMock = meaningStub();
    render(<SearchPage />);
    expect(modeSwitch()).toBeChecked();
    fireEvent.change(searchInput(), { target: { value: "budget" } });
    await waitFor(() => expect(lastSearchBody(fetchMock).mode).toBe("meaning"));
    expect(window.location.hash).toBe("#/search?q=budget&by=meaning");
  });

  it("searchHref/parseSearchFilters round-trip by=meaning", () => {
    expect(searchHref({ q: "x", by: true })).toBe("#/search?q=x&by=meaning");
    expect(parseSearchFilters("q=x&by=meaning")).toMatchObject({ q: "x", by: true });
    expect(parseSearchFilters("q=x")).not.toHaveProperty("by");
    expect(hrefFor.search("x", { by: true })).toBe("#/search?q=x&by=meaning");
    expect(searchBody({ ...DEFAULT_SEARCH, q: "x", by: true })).toMatchObject({ q: "x", mode: "meaning" });
    expect(searchBody({ ...DEFAULT_SEARCH, q: "x" })).not.toHaveProperty("mode");
    expect(recordingBody({ ...DEFAULT_SEARCH, q: "x", by: true }, "j1")).toMatchObject({ mode: "meaning", job_id: "j1" });
  });
});

describe("Mixed results: badges, count line and order (change 41b)", () => {
  it("shows word/meaning badges only when both kinds are present", async () => {
    const fetchMock = meaningStub({
      search: () =>
        json({
          hits: [hit({ via: "word" }), meaningHit(), meaningHit({ start: 1500, idx: 9 })],
          total: 9,
          recordings: 3,
          by_meaning: 5,
          mode: "meaning",
          semantic: { used: true, indexed: 1284 },
          next_cursor: null,
        }),
    });
    window.history.replaceState(null, "", "#/search?q=hiring&by=meaning");
    const { container } = render(<SearchPage />);
    await screen.findByText("Weekly sync.m4a");

    const badges = [...container.querySelectorAll(".mk")];
    expect(badges.map((b) => b.textContent)).toEqual(["word", "meaning", "meaning"]);
    expect(badges[0]).toHaveClass("word");
    expect(badges[1]).toHaveClass("sem");
    expect(badges[1]).toHaveAttribute("title", "Found by meaning — no words in common with your search");
    expect(container.querySelectorAll(".snips.mixed")).toHaveLength(1);

    expect(container.querySelector(".smeta")).toHaveTextContent("9 results in 3 recordings · 5 by meaning");
    expect(container.querySelector(".smeta .right")).toHaveTextContent("best match first");
    // the meaning snippet's link name says why it is in the list
    expect(screen.getAllByRole("link", { name: /Open Weekly sync\.m4a at .*found by meaning/ }).length).toBe(2);
    expect(lastSearchBody(fetchMock).mode).toBe("meaning");
  });

  it("one kind only: no badges, and the note says what the meaning layer did", async () => {
    meaningStub({
      search: () =>
        json({
          hits: [hit({ via: "word" }), hit({ start: 90, via: "word" })],
          total: 2,
          recordings: 2,
          by_meaning: 0,
          mode: "meaning",
          semantic: { used: true, indexed: 1284 },
          next_cursor: null,
        }),
    });
    const { container } = render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "hiring" } });
    await waitFor(() => expect(window.location.hash).toBe("#/search?q=hiring"));
    fireEvent.click(modeSwitch());
    await waitFor(() => expect(container.querySelector(".smeta .right")).toHaveTextContent("no meaning matches"));
    expect(container.querySelector(".mk")).toBeNull();
    expect(container.querySelector(".smeta")).toHaveTextContent("2 results in 2 recordings");
    expect(container.querySelector(".smeta")).not.toHaveTextContent("by meaning");
  });

  it("Show N more does not flip the grid: mixed is decided from the initial page", () => {
    // The page's first answer is word-only; the expansion adds a meaning hit. Badges (and the 3-column
    // grid) must not appear mid-click, so `mixed` ignores the expanded hits.
    const { container } = render(
      <SearchResults
        hits={[hit({ via: "word" }), hit({ start: 90, via: "word" })]}
        query="hiring"
        expanded={{ j1: [meaningHit({ start: 130 })] }}
        onShowMore={() => {}}
      />,
    );
    expect(container.querySelectorAll(".snip")).toHaveLength(3);
    expect(container.querySelector(".mk")).toBeNull();
    expect(container.querySelector(".snips")).not.toHaveClass("mixed");
  });

  it("helpers: mixed detection, the by-meaning count and the count-line note", () => {
    expect(isMixed([{ via: "word" }])).toBe(false);
    expect(isMixed([{ via: "meaning" }, {}])).toBe(true);
    expect(isMixed([])).toBe(false);
    expect(meaningCount([{ via: "meaning" }, { via: "word" }], 5)).toBe(5);
    expect(meaningCount([{ via: "meaning" }, { via: "word" }])).toBe(1);
    expect(meaningNote({ on: false, index: "ready", byMeaning: 3 })).toBe("newest first");
    expect(meaningNote({ on: true, index: "none", byMeaning: 0 })).toBe("word matches only");
    expect(meaningNote({ on: true, index: "building", byMeaning: 0 })).toBe("word matches only for now");
    expect(meaningNote({ on: true, index: "error", byMeaning: 0 })).toBe("word matches only");
    expect(meaningNote({ on: true, index: "ready", byMeaning: 5 })).toBe("best match first");
    expect(meaningNote({ on: true, index: "ready", byMeaning: 0 })).toBe("no meaning matches");
    expect(meaningNote({ on: true, index: null, semantic: { used: false, reason: "building" }, byMeaning: 0 })).toBe(
      "word matches only for now",
    );
    expect(meaningNote({ on: true, index: null, semantic: { used: true }, byMeaning: 2 })).toBe("best match first");
  });

  it("no matches at all: the meaning copy replaces #35's hint", async () => {
    meaningStub({
      search: () =>
        json({ hits: [], total: 0, recordings: 0, by_meaning: 0, mode: "meaning", semantic: { used: true, indexed: 900 }, next_cursor: null }),
    });
    render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "hiring" } });
    await waitFor(() => expect(window.location.hash).toBe("#/search?q=hiring"));
    fireEvent.click(modeSwitch());
    await screen.findByText("No line has these words, and nothing in the index was close in meaning.");
    expect(screen.getByText(/Try a shorter phrase, the way you would say it out loud/)).toBeInTheDocument();
  });
});

describe("The Local index strip, drawer and callout (change 41c/41d)", () => {
  const openMeaning = async (container: HTMLElement) => {
    fireEvent.change(searchInput(), { target: { value: "hiring" } });
    await waitFor(() => expect(window.location.hash).toBe("#/search?q=hiring"));
    fireEvent.click(modeSwitch());
    await waitFor(() => expect(container.querySelector(".idxbox") ?? document.querySelector(".sneed")).not.toBeNull());
  };

  it("ready: one status line, Details opens the five rows, Rebuild and Delete call the API", async () => {
    const fetchMock = meaningStub();
    const { container } = render(<SearchPage />);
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
    // the baked model's size, and that it ships with the app (no runtime download)
    expect(panel).toHaveTextContent("~240 MB shipped with the app");
    expect(panel).toHaveTextContent("Nothing leaves this machine");

    fireEvent.click(within(panel as HTMLElement).getByRole("button", { name: "Rebuild index" }));
    await waitFor(() => expect(called(fetchMock, "/api/search/rebuild")).toBe(true));

    // the drawer stays open; Delete index is the second action in it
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
      status: indexStatus({
        state: "building",
        progress: 0.41,
        done: 120,
        total: 300,
        built_at: null,
        eta_sec: 120,
      }),
      search: () =>
        json({
          hits: [hit({ via: "word" })],
          total: 1,
          recordings: 1,
          by_meaning: 0,
          mode: "meaning",
          semantic: { used: false, reason: "building" },
          next_cursor: null,
        }),
    });
    const { container } = render(<SearchPage />);
    await openMeaning(container);
    const strip = await waitFor(() => {
      const el = container.querySelector(".idx");
      expect(el).toHaveTextContent("Building index · 41% · 120 of 300 recordings");
      return el as HTMLElement;
    });
    expect(strip).toHaveTextContent("about 2 min left");
    // the progress text is not a live region: a percentage that changes every 2 s must not speak
    expect(strip).not.toHaveAttribute("aria-live");
    expect(container.querySelector(".sr[role=status]")).not.toBeNull();
    expect(container.querySelector(".pbar i")).toHaveStyle({ width: "41%" });
    expect(container.querySelector(".smeta .right")).toHaveTextContent("word matches only for now");

    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(called(fetchMock, "/api/index/stop")).toBe(true));
  });

  it("error: the backend's sentence, red, with Retry", async () => {
    const fetchMock = meaningStub({
      status: indexStatus({ state: "error", built_at: null, error: "the database is out of space" }),
    });
    const { container } = render(<SearchPage />);
    await openMeaning(container);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't build the index — the database is out of space.");
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(called(fetchMock, "/api/index/build")).toBe(true));
  });

  it("no index yet: the callout states the baked model and the opt-in, Build enables the mode and builds, Turn off closes it", async () => {
    const fetchMock = meaningStub({
      status: indexStatus({ state: "none", recordings: 0, paragraphs: 0, bytes: 0, built_at: null, progress: 0, done: 0, enabled: false }),
      search: () =>
        json({
          hits: [hit({ via: "word" })],
          total: 1,
          recordings: 1,
          by_meaning: 0,
          mode: "meaning",
          semantic: { used: false, reason: "none" },
          next_cursor: null,
        }),
    });
    const { container } = render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "hiring" } });
    await waitFor(() => expect(window.location.hash).toBe("#/search?q=hiring"));
    fireEvent.click(modeSwitch());

    await screen.findByText("Search by meaning needs a local index");
    expect(container.querySelector(".idxbox")).toBeNull();
    expect(screen.getByText("Nothing leaves this machine.")).toBeInTheDocument();
    // ~240 MB, baked into the image: no runtime download and no 118 MB claim
    expect(screen.getByText(/\(~240 MB\) ships with the app — nothing is downloaded at run time/)).toBeInTheDocument();
    // the app-wide switch is off, so Build turns it on first — the callout says so
    expect(screen.getByText("Build index also turns on meaning search for this app.")).toBeInTheDocument();
    expect(container.querySelector(".smeta .right")).toHaveTextContent("word matches only");

    // Build first turns the app-wide switch on (409 otherwise), then starts the build
    fireEvent.click(screen.getByRole("button", { name: "Build index" }));
    await waitFor(() => expect(called(fetchMock, "/api/settings")).toBe(true));
    await waitFor(() => expect(called(fetchMock, "/api/index/build")).toBe(true));
    const settings = JSON.parse(String(fetchMock.mock.calls.find((c) => String(c[0]) === "/api/settings")![1]!.body));
    expect(settings).toEqual({ search_semantic: true });
  });

  it("no opt-in clause when meaning search is already on", async () => {
    meaningStub({
      status: indexStatus({ state: "none", recordings: 0, paragraphs: 0, bytes: 0, built_at: null, progress: 0, done: 0, enabled: true }),
    });
    render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "hiring" } });
    await waitFor(() => expect(window.location.hash).toBe("#/search?q=hiring"));
    fireEvent.click(modeSwitch());
    await screen.findByText("Search by meaning needs a local index");
    expect(screen.queryByText("Build index also turns on meaning search for this app.")).toBeNull();
  });

  it("Turn off closes the mode without touching the index", async () => {
    const fetchMock = meaningStub({ status: indexStatus({ state: "none" }) });
    const { container } = render(<SearchPage />);
    fireEvent.change(searchInput(), { target: { value: "hiring" } });
    await waitFor(() => expect(window.location.hash).toBe("#/search?q=hiring"));
    fireEvent.click(modeSwitch());
    await screen.findByText("Search by meaning needs a local index");

    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    expect(modeSwitch()).not.toBeChecked();
    expect(screen.queryByText("Search by meaning needs a local index")).toBeNull();
    expect(container.querySelector(".idxbox")).toBeNull();
    expect(localStorage.getItem(MEANING_KEY)).toBe("0");
    expect(called(fetchMock, "/api/index/build")).toBe(false);
  });

  it("normalises both status shapes and derives the percentage", () => {
    const consoleShape = normaliseIndexStatus({
      state: "building",
      recordings: 12,
      paragraphs: 40,
      bytes: 2048,
      progress: 0.41,
      done: 12,
      total: 30,
    });
    expect(consoleShape).toMatchObject({ state: "building", recordings: 12, paragraphs: 40, bytes: 2048, progress: 0.41 });
    expect(progressPct(consoleShape)).toBe(41);

    const searchShape = normaliseIndexStatus({
      enabled: true,
      state: "building",
      model: "local multilingual",
      jobs: 3,
      chunks: 9,
      size_bytes: 100,
      building: { done: 3, total: 12 },
    });
    expect(searchShape).toMatchObject({ recordings: 3, paragraphs: 9, bytes: 100, done: 3, total: 12 });
    expect(progressPct(searchShape)).toBe(25);
    // a partial 202 keeps what the previous status knew
    expect(normaliseIndexStatus({ state: "building" }, searchShape)).toMatchObject({ recordings: 3, total: 12, model: "local multilingual" });
    // a console-shaped ready answer may omit total: the recording count stands in, so a later partial
    // build answer never prints "0 of 0"
    const readyRaw = normaliseIndexStatus({ state: "ready", jobs: 300, chunks: 1284, size_bytes: 100, building: null });
    expect(readyRaw.total).toBe(300);
    expect(normaliseIndexStatus({ state: "building" }, readyRaw)).toMatchObject({ done: 0, total: 300 });
    expect(estimateEta({ ...searchShape, eta_sec: 120 }, null, 0)).toBe(120);
    expect(estimateEta(searchShape, null, 0)).toBeNull();
  });

  it("a partial 202 starts the bar at 0%, not the previous build's 100%", async () => {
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
    const { container } = render(<SearchPage />);
    await openMeaning(container);
    await screen.findByText("Local index");
    fireEvent.click(screen.getByRole("button", { name: /Details/ }));
    fireEvent.click(within(container.querySelector(".idxpanel") as HTMLElement).getByRole("button", { name: "Rebuild index" }));
    await waitFor(() => expect(called(fetchMock, "/api/search/rebuild")).toBe(true));
    await waitFor(() => expect(container.querySelector(".idx")).toHaveTextContent("0% · 0 of 300 recordings"));
    expect(container.querySelector(".pbar i")).toHaveStyle({ width: "0%" });
  });

  it("polls fast while this page sees a build, slowly otherwise, and never after unmount", async () => {
    vi.useFakeTimers();
    try {
      const fetchMock = stub(() => json(indexStatus({ state: "building", progress: 0.1, done: 10, total: 100, built_at: null })));
      window.history.replaceState(null, "", "#/search?by=meaning");
      const { unmount } = render(<SearchPage />);
      // the initial status read for the mode
      await act(async () => {
        await Promise.resolve();
      });
      await act(async () => {
        await Promise.resolve();
      });
      expect(fetchMock.mock.calls.filter((c) => String(c[0]) === "/api/index/status")).toHaveLength(1);
      await act(async () => {
        vi.advanceTimersByTime(2000);
      });
      expect(fetchMock.mock.calls.filter((c) => String(c[0]) === "/api/index/status")).toHaveLength(2);
      unmount();
      await act(async () => {
        vi.advanceTimersByTime(6000);
      });
      expect(fetchMock.mock.calls.filter((c) => String(c[0]) === "/api/index/status")).toHaveLength(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("with a ready index the poll is slow (15 s), so a build started elsewhere is still noticed", async () => {
    vi.useFakeTimers();
    try {
      const fetchMock = stub(() => json(indexStatus()));
      window.history.replaceState(null, "", "#/search?by=meaning");
      const { unmount } = render(<SearchPage />);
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
      expect(statusCalls()).toBe(1); // no 2 s poll without a build on screen
      await act(async () => {
        vi.advanceTimersByTime(INDEX_SLOW_POLL_MS - INDEX_POLL_MS);
      });
      expect(statusCalls()).toBe(2);
      unmount();
    } finally {
      vi.useRealTimers();
    }
  });
});
