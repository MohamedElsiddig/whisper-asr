/**
 * Hidden lines on every transcript (owner, 2 Nov — extends change 27b). A quiet `Hidden lines: N (show)`
 * control in the transcript toolbar; show mixes every filtered line (any speaker) back in by time, dimmed and
 * tagged with why it was hidden. One fetch (include_filtered) shared with the no-mic notice.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Cleanup, JobDetail, Segment } from "../api/types";
import { JobCard } from "../components/JobCard";
import { hiddenCount } from "../components/HiddenLines";
import { hiddenReason, hiddenTag } from "../components/Transcript";
import * as clip from "../lib/clipboard";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const KEPT: Segment[] = [
  { idx: 1, start: 4, end: 8, text: "We ship on Thursday." },
  { idx: 3, start: 30, end: 34, text: "Then the review." },
];
const HIDDEN: Segment[] = [
  { idx: 0, start: 0, end: 2, text: "Thank you.", filtered: true, filter_reason: "filler" },
  { idx: 2, start: 9, end: 30, text: "Okay.", filtered: true, filter_reason: "call_long_span" },
  { idx: 4, start: 40, end: 41, text: "...", filtered: true, filter_reason: "silent" },
];

const job = (o: Partial<JobDetail> = {}) =>
  ({
    id: "jh",
    filename: "meeting.m4a",
    status: "done",
    audio_sec: 45,
    language: "en",
    language_req: "auto",
    language_source: "detected",
    audio_available: true,
    segment_count: 2,
    filtered_count: 3,
    created_at: new Date().toISOString(),
    finished_at: new Date().toISOString(),
    processing_sec: 3,
    speed_x: 15,
    channels: 1,
    hidden_count: null,
    mic_note: null,
    segments: KEPT,
    documents: { status: "none", error: null, files: [] },
    cleanup: null,
    ...o,
  }) as unknown as JobDetail;

const full = (j: JobDetail) => ({ ...j, segments: [...KEPT, ...HIDDEN].sort((a, b) => a.start - b.start) }) as JobDetail;
const toggle = () => within(screen.getByRole("group", { name: "Hidden lines" })).getByRole("button");

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal("fetch", vi.fn(async () => json({})));
  act(() => setStateForTests({ providers: [], settings: null, builtinText: null }));
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("hidden lines: count and reasons", () => {
  it("N is filtered_count, else the per-speaker counts, else unknown", () => {
    expect(hiddenCount(job())).toBe(3);
    expect(hiddenCount(job({ filtered_count: undefined, hidden_count: { you: 2, others: 1 } }))).toBe(3);
    expect(hiddenCount(job({ filtered_count: undefined, hidden_count: null }))).toBeNull();
  });
  it("maps every backend reason to short plain words", () => {
    expect(hiddenReason("filler")).toBe("filler");
    expect(hiddenReason("silent")).toBe("silence");
    expect(hiddenReason("call_long_span")).toBe("stretched");
    expect(hiddenReason(null)).toBe("not speech");
    expect(hiddenTag("silent")).toBe("hidden · silence");
  });
});

describe("hidden lines toggle (every transcript)", () => {
  it("is off by default; show fetches once with include_filtered and mixes all hidden lines in by time", async () => {
    const spy = vi.spyOn(api, "job").mockResolvedValue(full(job()));
    const { container } = render(<JobCard job={job()} onNew={() => {}} />);
    const btn = toggle();
    expect(btn).toHaveTextContent("Hidden lines: 3 (show)");
    expect(btn).toHaveAttribute("aria-expanded", "false");
    expect(container.querySelectorAll("li.hid")).toHaveLength(0);

    fireEvent.click(btn);
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(3));
    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenCalledWith("jh", true);
    expect(toggle()).toHaveTextContent("Hidden lines: 3 (hide)");
    expect(toggle()).toHaveAttribute("aria-expanded", "true");
    // ordered by time, kept and hidden mixed
    const rows = [...container.querySelectorAll(".segs li[data-idx]")].map((li) => li.getAttribute("data-idx"));
    expect(rows).toEqual(["0", "1", "2", "3", "4"]);
    expect(screen.getByText("hidden · filler")).toBeInTheDocument();
    expect(screen.getByText("hidden · stretched")).toBeInTheDocument();
    expect(screen.getByText("hidden · silence")).toBeInTheDocument();

    // hide and show again: no second fetch
    fireEvent.click(toggle());
    expect(container.querySelectorAll("li.hid")).toHaveLength(0);
    fireEvent.click(toggle());
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(3));
    expect(spy).toHaveBeenCalledTimes(1);
  });

  it("no hidden lines: no control at all", () => {
    render(<JobCard job={job({ filtered_count: 0 })} onNew={() => {}} />);
    expect(screen.queryByRole("group", { name: "Hidden lines" })).toBeNull();
  });

  it("count missing: '(show hidden lines)', then the count the fetch found", async () => {
    vi.spyOn(api, "job").mockResolvedValue(full(job()));
    render(<JobCard job={job({ filtered_count: undefined })} onNew={() => {}} />);
    expect(toggle()).toHaveTextContent(/^\(show hidden lines\)$/);
    fireEvent.click(toggle());
    await waitFor(() => expect(toggle()).toHaveTextContent("Hidden lines: 3 (hide)"));
  });

  it("a failed fetch says so and can be tried again", async () => {
    const spy = vi.spyOn(api, "job").mockRejectedValueOnce(new Error("down")).mockResolvedValue(full(job()));
    const { container } = render(<JobCard job={job()} onNew={() => {}} />);
    fireEvent.click(toggle());
    await waitFor(() => expect(toggle()).toHaveTextContent("(couldn't load · try again)"));
    fireEvent.click(toggle());
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(3));
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it("works from the keyboard: Enter and Space flip aria-expanded", async () => {
    vi.spyOn(api, "job").mockResolvedValue(full(job()));
    const user = userEvent.setup();
    const { container } = render(<JobCard job={job()} onNew={() => {}} />);
    toggle().focus();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(toggle()).toHaveAttribute("aria-expanded", "true"));
    expect(container.querySelectorAll("li.hid")).toHaveLength(3);
    expect(document.activeElement).toBe(toggle());
    await user.keyboard(" ");
    expect(toggle()).toHaveAttribute("aria-expanded", "false");
    expect(container.querySelectorAll("li.hid")).toHaveLength(0);
  });

  it("a fetch that answers after a job switch never lands on the next job (W1)", async () => {
    let resolveA: (d: JobDetail) => void = () => {};
    const spy = vi.spyOn(api, "job").mockImplementationOnce(() => new Promise<JobDetail>((r) => (resolveA = r)));
    const a = job();
    const b = job({ id: "jb", filename: "other.m4a", segments: [{ idx: 0, start: 1, end: 3, text: "Job B line." }], segment_count: 1, filtered_count: 1 });
    const { container, rerender } = render(<JobCard job={a} onNew={() => {}} />);
    fireEvent.click(toggle());
    await waitFor(() => expect(toggle()).toHaveTextContent("(loading…)"));
    rerender(<JobCard job={b} onNew={() => {}} />);
    await act(async () => resolveA(full(a)));
    expect(container.querySelectorAll("li.hid")).toHaveLength(0);
    expect(screen.queryByText("Thank you.")).toBeNull();
    expect(toggle()).toHaveTextContent("Hidden lines: 1 (show)");
    expect(toggle()).toHaveAttribute("aria-expanded", "false");
    // job B's own show fetches job B
    spy.mockResolvedValueOnce({ ...b, segments: [{ idx: 1, start: 4, end: 5, text: "Bye.", filtered: true, filter_reason: "filler" }, ...b.segments!] } as JobDetail);
    fireEvent.click(toggle());
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(1));
    expect(spy).toHaveBeenLastCalledWith("jb", true);
  });

  it("hidden lines cannot be edited; kept lines still can", async () => {
    vi.spyOn(api, "job").mockResolvedValue(full(job()));
    const { container } = render(<JobCard job={job()} onNew={() => {}} />);
    expect(screen.getAllByRole("button", { name: "Edit this line" })).toHaveLength(2);
    fireEvent.click(toggle());
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(3));
    expect(screen.getAllByRole("button", { name: "Edit this line" })).toHaveLength(2);
    for (const li of container.querySelectorAll("li.hid")) expect(within(li as HTMLElement).queryByRole("button", { name: "Edit this line" })).toBeNull();
    // Full text: no sentence pencil on a hidden sentence either
    fireEvent.click(screen.getByRole("button", { name: "Full text" }));
    expect(container.querySelectorAll(".ftext .fs.hid")).toHaveLength(3);
    for (const sp of container.querySelectorAll(".ftext .fs.hid")) expect(within(sp as HTMLElement).queryByRole("button", { name: "Edit this sentence" })).toBeNull();
    expect(screen.getAllByRole("button", { name: "Edit this sentence" })).toHaveLength(2);
  });

  it("a hidden line's time still seeks the audio", async () => {
    vi.spyOn(api, "job").mockResolvedValue(full(job()));
    const { container } = render(<JobCard job={job()} onNew={() => {}} />);
    fireEvent.click(toggle());
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(3));
    const ts = within(container.querySelector('li.hid[data-idx="2"]') as HTMLElement).getByRole("button", { name: "Play from 00:09" });
    expect(ts).not.toBeDisabled();
  });

  it("Copy keeps leaving hidden lines out while they are shown", async () => {
    vi.spyOn(api, "job").mockResolvedValue(full(job()));
    const spy = vi.spyOn(clip, "copyText").mockResolvedValue(true);
    const { container } = render(<JobCard job={job()} onNew={() => {}} />);
    fireEvent.click(toggle());
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(3));
    fireEvent.click(screen.getByRole("button", { name: /^Copy/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Copy text" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("We ship on Thursday.\nThen the review."));
  });

  it("a refilter (filtered_count changes) resets, so N and the shown lines cannot disagree (W2)", async () => {
    const spy = vi.spyOn(api, "job").mockResolvedValue(full(job()));
    const j = job();
    const { container, rerender } = render(<JobCard job={j} onNew={() => {}} />);
    fireEvent.click(toggle());
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(3));
    rerender(<JobCard job={{ ...j, segments: [{ idx: 0, start: 0, end: 2, text: "Thank you." }, ...KEPT], filtered_count: 2 }} onNew={() => {}} />);
    expect(container.querySelectorAll("li.hid")).toHaveLength(0);
    expect(toggle()).toHaveTextContent("Hidden lines: 2 (show)");
    fireEvent.click(toggle());
    await waitFor(() => expect(spy).toHaveBeenCalledTimes(2));
  });

  it("a line kept since the fetch is not shown twice (same count)", async () => {
    vi.spyOn(api, "job").mockResolvedValue(full(job()));
    const j = job();
    const { container, rerender } = render(<JobCard job={j} onNew={() => {}} />);
    fireEvent.click(toggle());
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(3));
    rerender(<JobCard job={{ ...j, segments: [{ idx: 0, start: 0, end: 2, text: "Thank you." }, ...KEPT] }} onNew={() => {}} />);
    expect(container.querySelectorAll('.segs li[data-idx="0"]')).toHaveLength(1);
    expect(container.querySelectorAll("li.hid")).toHaveLength(2);
  });

  it("over 250 rows (windowed lists) the hidden lines are still mixed in and tagged", async () => {
    const many: Segment[] = Array.from({ length: 260 }, (_, i) => ({ idx: i * 2 + 1, start: i * 5 + 1, end: i * 5 + 3, text: `kept ${i}` }));
    const hid: Segment[] = [{ idx: 0, start: 0, end: 1, text: "Thank you.", filtered: true, filter_reason: "filler" }];
    const big = job({ segments: many, segment_count: 260, filtered_count: 1 });
    vi.spyOn(api, "job").mockResolvedValue({ ...big, segments: [...hid, ...many] } as JobDetail);
    const { container } = render(<JobCard job={big} onNew={() => {}} />);
    fireEvent.click(toggle());
    await waitFor(() => expect(container.querySelector('li.hid[data-idx="0"]')).not.toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "Full text" }));
    await waitFor(() => expect(container.querySelector(".ftext .fs.hid")).not.toBeNull());
    expect(container.querySelector(".ftext .fs.hid .htag")).toHaveTextContent("hidden · filler");
  });

  it("the cleaned view shows the cleaned copy and says the hidden lines are in Original only", async () => {
    vi.spyOn(api, "job").mockResolvedValue(full(job()));
    const CLEANUP: Cleanup = {
      status: "done", progress: 1, batches: 1, batches_done: 1, failed_batches: 0, lines_changed: 1, words_changed: 1,
      provider: "lmstudio", model: "m", error: null, sec: 1, created_at: new Date().toISOString(), lines_edited: 0, mode: "original",
    };
    const cleaned = [
      { idx: 1, start: 4, end: 8, text: "We ship on Thursday!", changed: true, changed_words: [] },
      { idx: 3, start: 30, end: 34, text: "Then the review.", changed: false, changed_words: [] },
    ];
    const j = job({ cleanup: CLEANUP, segments_cleaned: cleaned } as Partial<JobDetail>);
    const { container } = render(<JobCard job={j} onNew={() => {}} />);
    fireEvent.click(toggle());
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(3));
    fireEvent.click(screen.getByRole("button", { name: "Cleaned" }));
    await screen.findByText("We ship on Thursday!");
    const grp = screen.getByRole("group", { name: "Hidden lines" });
    expect(grp).toHaveTextContent("Hidden lines: 3 · Original only");
    expect(within(grp).getByTitle(/cleaned copy never had them/)).toBeInTheDocument();
    expect(within(grp).queryByRole("button")).toBeNull();
    expect(container.querySelectorAll("li.hid")).toHaveLength(0);
    // back to the original: still on
    fireEvent.click(screen.getByRole("button", { name: "Original" }));
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(3));
  });
});

describe("no-mic notice (27b) shares the same hook", () => {
  const nomic = () => job({ channels: 2, mic_note: "no_speech", hidden_count: { you: 2, others: 1 }, filtered_count: 3,
    segments: KEPT.map((s) => ({ ...s, speaker: "others" as const })) });
  it("the notice and the toolbar flip together, with one fetch", async () => {
    const spy = vi.spyOn(api, "job").mockResolvedValue(full(nomic()));
    const { container } = render(<JobCard job={nomic()} onNew={() => {}} />);
    const notice = container.querySelector("li.nomic")!;
    expect(notice).toHaveTextContent("No speech detected on your mic · Hidden lines: 2 (show)");
    expect(toggle()).toHaveTextContent("Hidden lines: 3 (show)");
    fireEvent.click(within(notice as HTMLElement).getByRole("button", { name: "(show)" }));
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(3));
    expect(toggle()).toHaveAttribute("aria-expanded", "true");
    expect(within(container.querySelector("li.nomic") as HTMLElement).getByRole("button", { name: "(hide)" })).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(toggle());
    expect(container.querySelectorAll("li.hid")).toHaveLength(0);
    expect(within(container.querySelector("li.nomic") as HTMLElement).getByRole("button", { name: "(show)" })).toBeInTheDocument();
    expect(spy).toHaveBeenCalledTimes(1);
  });
});

describe("hidden-line tag contrast (≥4.5:1, light and dark)", () => {
  const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
  const lum = (hex: string) => {
    const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  };
  const ratio = (a: string, b: string) => {
    const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m);
    return (x + 0.05) / (y + 0.05);
  };
  const token = (sel: string, name: string) => {
    const start = css.indexOf(`${sel} {`);
    const m = css.slice(start, css.indexOf("}", start)).match(new RegExp(`${name.replace(/-/g, "\\-")}:\\s*(#[0-9a-fA-F]{6})`));
    return m![1];
  };
  it("the row is dimmed by colour, never by an opacity that would also fade the tag", () => {
    expect(css).not.toMatch(/\.segs li\.hid\s*\{[^}]*opacity/);
    expect(css).not.toMatch(/\.ftext \.fs\.hid\s*\{[^}]*opacity/);
    expect(css).toMatch(/\.segs li\.hid p \{ color: var\(--faint\); \}/);
  });
  for (const [theme, sel] of [["light", ":root"], ["dark", "[data-theme=dark]"]] as const)
    it(`${theme}: --faint (tag and dimmed text) on --surface, --inset and the playing row`, () => {
      for (const bg of ["--surface", "--inset", "--primary-soft"]) expect(ratio(token(sel, "--faint"), token(sel, bg))).toBeGreaterThanOrEqual(4.5);
    });
});

describe("call echo note (P4 S5, 78-9)", () => {
  const ECHO: Segment = { idx: 5, start: 10, end: 12, text: "We ship on Thursday.", speaker: "you", filtered: true, filter_reason: "echo" };
  const call = (o: Partial<JobDetail> = {}) => job({ channels: 2, hidden_count: { you: 1, others: 0 }, filtered_count: 1, echo_count: 1, ...o });

  it("says how many lines were hidden as echo; Show them mixes them in tagged 'hidden · echo', Hide them takes them out", async () => {
    vi.spyOn(api, "job").mockResolvedValue({ ...call(), segments: [...KEPT, ECHO].sort((a, b) => a.start - b.start) } as JobDetail);
    const { container } = render(<JobCard job={call()} onNew={() => {}} />);
    const note = container.querySelector(".segs li.nomic") as HTMLElement;
    expect(note).toHaveTextContent("1 line hidden as call echo — your mic picked up the call from your speakers. Headphones avoid it.");
    expect(toggle()).toHaveTextContent("Hidden lines: 1 (show)");
    fireEvent.click(within(note).getByRole("button", { name: "Show them" }));
    await waitFor(() => expect(container.querySelectorAll("li.hid")).toHaveLength(1));
    expect(screen.getByText("hidden · echo")).toHaveAttribute("title", "Hidden: the call's sound reached your mic through the speakers (echo)");
    expect(toggle()).toHaveTextContent("Hidden lines: 1 (hide)");
    fireEvent.click(within(container.querySelector(".segs li.nomic") as HTMLElement).getByRole("button", { name: "Hide them" }));
    expect(container.querySelectorAll("li.hid")).toHaveLength(0);
  });

  it("Hide call echo off: the note shows only when echo was found (and left in); none found, no note; on, no note", () => {
    act(() => setStateForTests({ settings: { echo_filter: false } as never }));
    const none = { echo_count: 0, echo_found: 0, filtered_count: 0, hidden_count: { you: 0, others: 0 } };
    const { container, rerender } = render(<JobCard job={call({ ...none, echo_found: 2 })} onNew={() => {}} />);
    expect(container.querySelector(".segs li.nomic")).toHaveTextContent("Call echo isn't hidden — “Hide call echo” is off in System → Storage & access → Transcription defaults.");
    rerender(<JobCard job={call(none)} onNew={() => {}} />);
    expect(container.querySelector(".segs li.nomic")).toBeNull();
    act(() => setStateForTests({ settings: { echo_filter: true } as never }));
    rerender(<JobCard job={call({ ...none, echo_found: 2 })} onNew={() => {}} />);
    expect(container.querySelector(".segs li.nomic")).toBeNull();
  });

  it("a one-channel job never shows it", () => {
    act(() => setStateForTests({ settings: { echo_filter: false } as never }));
    const { container } = render(<JobCard job={job({ echo_count: null })} onNew={() => {}} />);
    expect(container.querySelector(".segs li.nomic")).toBeNull();
  });
});
