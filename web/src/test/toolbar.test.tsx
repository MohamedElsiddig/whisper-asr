import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { JobDetail } from "../api/types";
import { JobCard } from "../components/JobCard";
import * as clip from "../lib/clipboard";

afterEach(() => vi.restoreAllMocks());
const base = {
  id: "j1", filename: "a.m4a", audio_sec: 62, language: "ar", language_req: "auto", language_source: "detected", audio_available: true, segment_count: 2,
  created_at: new Date().toISOString(), finished_at: new Date().toISOString(), processing_sec: 1, speed_x: 50, channels: 2,
  segments: [{ idx: 0, start: 0, end: 2, text: "hello", speaker: "you" }, { idx: 1, start: 3, end: 5, text: "hi", speaker: "others" }],
  documents: { status: "none", error: null, files: [] },
};
const job = (o: object) => ({ ...base, ...o }) as unknown as JobDetail;

describe("change 18: header + grouped toolbar", () => {
  it("done: status leads the meta, no badge, Upload another in the header, labelled groups in the toolbar", () => {
    act(() => setStateForTests({ providers: [] }));
    const { container } = render(<JobCard job={job({ status: "done" })} onNew={() => {}} />);
    expect(container.querySelector(".badge.done")).toBeNull();
    expect(container.querySelector(".jh small")!.textContent).toMatch(/^✓ Done · /);
    expect(within(container.querySelector(".jh") as HTMLElement).getByRole("button", { name: /Upload another/ })).toBeInTheDocument();
    const tb = screen.getByRole("toolbar", { name: "Transcript actions" });
    expect(within(tb).getByRole("group", { name: "View" })).toContainElement(within(tb).getByRole("button", { name: "Timestamps" }));
    expect(within(tb).getByRole("group", { name: "Documents" })).toContainElement(within(tb).getByRole("button", { name: "Generate documents" }));
  });
  it("Download ▾ lists the five exports with extensions and descriptions", () => {
    act(() => setStateForTests({ providers: [] }));
    render(<JobCard job={job({ status: "done" })} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Download/ }));
    const items = within(screen.getByRole("menu", { name: "Download" })).getAllByRole("menuitem");
    expect(items.map((i) => i.textContent)).toEqual([".txtplain text", ".txtwith timestamps", ".srtsubtitles", ".vttweb subtitles", ".jsonsegments"]);
    // change 38: the copy is always explicit (cleaned=0), never left to the job's stored switch
    expect(items[1]).toHaveAttribute("href", "/api/jobs/j1/export.txt?timestamps=1&cleaned=0");
    expect(items[0]).toHaveAttribute("download");
  });
  it("Copy ▾ copies with timestamps and speakers for two-channel jobs", async () => {
    act(() => setStateForTests({ providers: [] }));
    const spy = vi.spyOn(clip, "copyText").mockResolvedValue(true);
    render(<JobCard job={job({ status: "done" })} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /^Copy/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Copy with timestamps and speakers" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("[00:00] You: hello\n[00:03] Others: hi"));
  });
  it("other states keep the header pattern without a toolbar", () => {
    act(() => setStateForTests({ providers: [], jobs: [] }));
    const r = render(<JobCard job={job({ status: "running", progress: 0.3, segments: [] })} onNew={() => {}} />);
    expect(r.container.querySelector(".jh small")!.textContent).toMatch(/^● Running · /);
    expect(r.container.querySelector(".actsbar")).toBeNull();
    r.unmount();
    const f = render(<JobCard job={job({ status: "failed", error: "unsupported codec" })} onNew={() => {}} />);
    expect(f.container.querySelector(".jh small")!.textContent).toMatch(/^✗ Failed · /);
  });
});
