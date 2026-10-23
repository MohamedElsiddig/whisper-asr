import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { JobDetail, SearchHit } from "../api/types";
import { JobCard } from "../components/JobCard";
import { MobileTabs, Sidebar } from "../components/Shell";
import { jumpIndex } from "../components/Transcript";
import { hrefFor, parseHash } from "../lib/router";
import {
  groupHits,
  hitMeta,
  isSearchable,
  markedSnippet,
  mergeHits,
  parseSearchFilters,
  rangeForSince,
  recordingBody,
  rememberJump,
  searchBody,
  searchHref,
  sinceForRange,
} from "../lib/search";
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
