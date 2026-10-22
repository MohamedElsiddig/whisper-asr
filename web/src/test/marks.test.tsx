import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { setStateForTests } from "../api/store";
import type { JobDetail } from "../api/types";
import { JobCard } from "../components/JobCard";
import { FullText } from "../components/Transcript";

const segs = [0, 4, 9, 13, 17, 40, 60].map((s, i) => ({ idx: i, start: s, end: s + 3, text: `segment ${i}` }));
const marks = [{ t: 7, note: "pricing decision" }, { t: 12, note: "" }, { t: 61, note: "follow up with Sara" }];
const job = { id: "j", status: "done", filename: "a.ogg", audio_sec: 70, audio_available: true, segment_count: segs.length, created_at: new Date().toISOString(), segments: segs, marks, documents: { status: "none", error: null, files: [] } } as unknown as JobDetail;

describe("marks on a done job (P3.5)", () => {
  it("shows flag rows in Timestamps, a Marks (n) menu with jumps, and 'Show only marked moments'", () => {
    act(() => setStateForTests({ providers: [] }));
    const { container } = render(<JobCard job={job} onNew={() => {}} />);
    const rows = [...container.querySelectorAll(".segs > li")].map((li) => (li.classList.contains("smark") ? "M" : "S"));
    expect(rows.join("")).toBe("SSMSMSSSSM"); // each mark sits after the segment it falls in
    expect(screen.getByText("pricing decision")).toBeInTheDocument();
    expect(screen.getAllByText("no note").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: /Marks \(3\)/ }));
    const menu = screen.getByRole("menu", { name: "Marks" });
    expect(within(menu).getAllByRole("menuitem").map((i) => i.textContent)).toEqual(["⚑ 00:07pricing decision", "⚑ 00:12no note", "⚑ 01:01follow up with Sara", "Show only marked moments"]);
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Show only marked moments" }));
    const shown = [...container.querySelectorAll(".segs > li:not(.smark) p")].map((p) => p.textContent);
    expect(shown).toEqual(["segment 0", "segment 1", "segment 2", "segment 3", "segment 4", "segment 6"]); // ±15 s around each mark
  });
  it("Full text shows ⚑ chips at the marked moments", () => {
    const { container } = render(<FullText segments={segs} active={-1} language="en" canSeek marks={marks} />);
    expect([...container.querySelectorAll(".fmark")].map((b) => b.textContent)).toEqual(["⚑ 00:07", "⚑ 00:12", "⚑ 01:01"]);
  });
});
