import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { JobDetail, SearchHit } from "../api/types";
import { JobCard } from "../components/JobCard";
import { MobileTabs, Sidebar } from "../components/Shell";
import { jumpIndex } from "../components/Transcript";
import { hrefFor, legacyRedirect, parseHash } from "../lib/router";
import { groupHits, hitMeta, isSearchable, markedSnippet, mergeHits, parseSearchFilters, rangeForSince, recordingBody, rememberJump, searchBody, sinceForRange } from "../lib/search";
import { historyHref, parseHistoryFilters } from "../lib/history";

// Read the real stylesheet (Vitest stubs CSS imports with css:false).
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



describe("router: the History URL and ?t= (change 35, 52b)", () => {
  it("parses #/history (and the retired #/search) with its query and filters", () => {
    for (const base of ["#/history", "#/search"]) {
      expect(parseHash(base)).toMatchObject({ page: "history", jobId: null, t: null });
      expect(parseHash(`${base}?q=budget`)).toMatchObject({ page: "history", q: "budget" });
      expect(
        parseHash(`${base}?q=%D8%A7%D9%84%D9%85%D9%8A%D8%B2%D8%A7%D9%86%D9%8A%D8%A9&lang=ar&range=30d&filtered=1&model=turbo&source=link&status=done`),
      ).toMatchObject({
        page: "history",
        q: "الميزانية",
        lang: "ar",
        range: "30d",
        filtered: true,
        model: "turbo",
        source: "link",
        status: "done",
      });
    }
    // unknown values fall back to the page's defaults
    expect(parseHash("#/history?lang=de&range=2y").lang).toBeUndefined();
    expect(parseHash("#/history?lang=de&range=2y").range).toBeUndefined();
    expect(parseHash("#/history?filtered=0").filtered).toBeUndefined();
    expect(parseHash("#/history?model=medium&source=email&status=zombie")).not.toMatchObject({
      model: expect.anything(),
      source: expect.anything(),
      status: expect.anything(),
    });
    expect(parseHistoryFilters("model=turbo&source=call&status=failed")).toEqual({ model: "turbo", source: "call", status: "failed" });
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
    expect(parseHash("#/job/abc?t=812.4")).toMatchObject({ page: "job", jobId: "abc", t: 812.4 });
    expect(parseHash("#/job/abc?t=0").t).toBe(0);
    expect(parseHash("#/job/abc").t).toBeNull();
    expect(parseHash("#/job/abc?t=oops").t).toBeNull();
    expect(parseHash("#/job/abc?t=-3").t).toBeNull();
    // a normal job opening keeps its hash
    expect(hrefFor.job("abc")).toBe("#/job/abc");
  });

  it("builds the History and jump links", () => {
    expect(hrefFor.history).toBe("#/history");
    expect(hrefFor.job("a b", 812.44)).toBe("#/job/a%20b?t=812.4");
    expect(historyHref({ q: " budget ", lang: "ar", range: "30d", filtered: true })).toBe(
      "#/history?q=budget&lang=ar&range=30d&filtered=1",
    );
    expect(historyHref({ q: "", range: "any", filtered: false })).toBe("#/history");
    expect(historyHref({ q: "budget", model: "large-v3", source: "call", status: "done" })).toBe(
      "#/history?q=budget&model=large-v3&source=call&status=done",
    );
    // 52c: a tab is a deep link; `?t=` survives it
    expect(hrefFor.jobTab("abc", "compare")).toBe("#/job/abc?tab=compare");
    expect(hrefFor.jobTab("abc", "transcript", 812.44)).toBe("#/job/abc?tab=transcript&t=812.4");
    expect(parseHash("#/job/abc?tab=cleanup")).toMatchObject({ page: "job", jobId: "abc", jobTab: "cleanup" });
    expect(parseHash("#/job/abc?tab=nonsense").jobTab).toBeUndefined();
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
describe("nav and phone tabs (change 52a)", () => {
  it("shows Transcribe · History · Dictation then Settings: System · API on both navs (#72-1 B)", () => {
    render(
      <>
        <Sidebar page="history" />
        <MobileTabs page="history" />
      </>,
    );
    const labels = ["Transcribe", "History", "Dictation", "System", "API"];
    const nav = screen.getByRole("navigation", { name: "Pages" });
    expect(within(nav).getAllByRole("link").map((a) => a.textContent)).toEqual(labels);
    expect(nav).toHaveTextContent("Settings");
    // the micro-label sits immediately before System
    const grp = nav.querySelector(".grp")!;
    expect(grp).toHaveTextContent("Settings");
    expect(grp.nextElementSibling).toHaveAttribute("href", "#/system");
    const tabs = screen.getByRole("navigation", { name: "Pages (compact)" });
    expect(within(tabs).getAllByRole("link").map((a) => a.textContent)).toEqual(labels);
    expect(within(tabs).getAllByRole("link")).toHaveLength(5);
    expect(within(tabs).getByRole("link", { name: "Dictation" })).toHaveAttribute("href", "#/dictation");
    expect(within(tabs).getByRole("link", { name: "History" })).toHaveAttribute("aria-current", "page");
  });

  it("a transcript lights History, not nothing (Compare/Clean up used to light none)", () => {
    render(
      <>
        <Sidebar page="job" />
        <MobileTabs page="job" />
      </>,
    );
    expect(within(screen.getByRole("navigation", { name: "Pages" })).getByRole("link", { name: "History" })).toHaveAttribute("aria-current", "page");
    expect(within(screen.getByRole("navigation", { name: "Pages (compact)" })).getByRole("link", { name: "History" })).toHaveAttribute("aria-current", "page");
  });

  it("five tabs (#72-1) each take what their word needs at 390 px; the strip scrolls rather than overflowing the page", () => {
    expect(css).toMatch(/\.mtabs a \{[^}]*flex: 1 1 0/);
    // #72: the later phone rule sizes each tab to its word, so `Transcribe` is never clipped next to four others
    const last = [...css.matchAll(/\.mtabs a \{([^}]*)\}/g)].map((m) => m[1]).filter((b) => /flex:/.test(b)).pop();
    expect(last).toMatch(/flex: 1 1 auto/);
    expect(css).toMatch(/\.mtabs \{[^}]*overflow-x: auto/);
  });
});

describe("old links redirect (change 52a/52b/52c)", () => {
  it("maps #/search, #/compare/{id} and #/cleanup/{id} to where they live now", () => {
    expect(legacyRedirect("#/search")).toBe("#/history");
    expect(legacyRedirect("#/search?q=budget&lang=ar&by=meaning")).toBe("#/history?q=budget&lang=ar&by=meaning");
    expect(legacyRedirect("#/compare/j1")).toBe("#/job/j1?tab=compare");
    expect(legacyRedirect("#/compare/j1?run=1")).toBe("#/job/j1?tab=compare&run=1");
    expect(legacyRedirect("#/cleanup/j1")).toBe("#/job/j1?tab=cleanup");
    expect(legacyRedirect("#/history?q=budget")).toBeNull();
    expect(legacyRedirect("#/job/j1?tab=compare")).toBeNull();
  });
});
